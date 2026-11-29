#version 3: fire spread model
#question: a fire is burning next to this square today. will this square burn tomorrow?

import os
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score

#same 1 km grid as la_fire_risk_map.py: 120 columns (west to east) x 122 rows (south to north)
WEST = -118.952
SOUTH = 33.723
LON_STEP = 0.010870
LAT_STEP = 0.009009
COLS = 120
ROWS = 122

ONE_DAY = pd.Timedelta(days=1)

#the 8 squares around a square, like the 8 boxes around the middle of tic-tac-toe
NEIGHBOR_STEPS = [(dc, dr) for dc in [-1, 0, 1] for dr in [-1, 0, 1] if (dc, dr) != (0, 0)]


#----- 1. fire dots -> which squares burned on which day -----

fires = pd.read_csv("fire_archive_SV-C2_814977.csv")
fires = fires[fires["type"] == 0].copy() #vegetation fires only
fires["col"] = ((fires["longitude"] - WEST) / LON_STEP).astype(int)
fires["row"] = ((fires["latitude"] - SOUTH) / LAT_STEP).astype(int)
fires["day"] = pd.to_datetime(fires["acq_date"])

#one row per burning square per day. frp = fire radiative power, how hot the fire was
burns = fires.groupby(["col", "row", "day"])["frp"].sum().reset_index()

on_fire = set(zip(burns["col"], burns["row"], burns["day"])) #every (col, row, day) that was burning

def burned_recently(col, row, day):
    #did this square burn in the 30 days before `day`? then the brush there is already gone
    return any((col, row, day - k * ONE_DAY) in on_fire for k in range(1, 31))


#----- 2. examples: every square touching a fire, every day -----

examples = []
for day, today in burns.groupby("day"):
    heat = {(col, row): frp for col, row, frp in zip(today["col"], today["row"], today["frp"])}

    neighbor_count = {} #square -> how many burning squares touch it
    neighbor_heat = {}  #square -> how hot those burning squares are together
    for (col, row), frp in heat.items():
        for dc, dr in NEIGHBOR_STEPS:
            square = (col + dc, row + dr)
            if square in heat:
                continue #already burning, nothing to predict
            neighbor_count[square] = neighbor_count.get(square, 0) + 1
            neighbor_heat[square] = neighbor_heat.get(square, 0) + frp

    for (col, row), count in neighbor_count.items():
        examples.append({
            "col": col,
            "row": row,
            "year": day.year,
            "burning_neighbors": count,
            "neighbor_heat": neighbor_heat[(col, row)],
            "fire_size_today": len(heat), #squares burning in the whole county today
            "burned_last_30_days": burned_recently(col, row, day),
            "burns_tomorrow": (col, row, day + ONE_DAY) in on_fire, #the answer
        })

data = pd.DataFrame(examples)


#----- 3. land cover: how much of each square is shrub, grass, buildings -----

def make_landcover():
    #ESA WorldCover 2021 map: every 10 m pixel is a number for what's there (20 shrub, 30 grass, 50 buildings)
    import rasterio
    from rasterio.windows import from_bounds

    with rasterio.open("ESA_WorldCover_10m_2021_v200_N33W120_Map.tif") as src:
        window = from_bounds(WEST, SOUTH, WEST + COLS * LON_STEP, SOUTH + ROWS * LAT_STEP, src.transform)
        height = round(window.height) // 10 #read every 10th pixel (100 m), still ~100 per square
        width = round(window.width) // 10
        pixels = src.read(1, window=window, out_shape=(height, width))

    #which square each pixel is in. the picture's top is north, but our row 0 is south, so rows are flipped
    pixel_col = ((np.arange(width) + 0.5) / width * COLS).astype(int)
    pixel_row = ROWS - 1 - ((np.arange(height) + 0.5) / height * ROWS).astype(int)
    pixel_square = (pixel_col[None, :] * ROWS + pixel_row[:, None]).ravel() #one number per square

    pixels_per_square = np.bincount(pixel_square, minlength=COLS * ROWS)
    land = pd.DataFrame({"col": np.arange(COLS * ROWS) // ROWS, "row": np.arange(COLS * ROWS) % ROWS})
    for name, code in {"shrub": 20, "grass": 30, "built": 50}.items():
        matching = np.bincount(pixel_square, weights=(pixels == code).ravel(), minlength=COLS * ROWS)
        land[name] = matching / pixels_per_square #share of the square, 0 to 1
    return land

if not os.path.exists("landcover.csv"):
    make_landcover().to_csv("landcover.csv", index=False) #slow, only the first time
land = pd.read_csv("landcover.csv")

data = data.merge(land, on=["col", "row"]) #also drops squares off the edge of the map


#----- 4. train on 2013-2021, test on 2022-2024 -----

features = ["burning_neighbors", "neighbor_heat", "fire_size_today", "burned_last_30_days", "shrub", "grass", "built"]
train = data[(data["year"] >= 2013) & (data["year"] <= 2021)]
test = data[data["year"] >= 2022].copy()

model = HistGradientBoostingClassifier(random_state=0)
model.fit(train[features], train["burns_tomorrow"])
test["risk"] = model.predict_proba(test[features])[:, 1] #0 = safe, 1 = sure it burns

spreads = test["burns_tomorrow"].sum()
top50_hits = test.nlargest(50, "risk")["burns_tomorrow"].sum()
print(f"{len(test)} squares next to a fire in 2022-2024, {spreads} burned the next day")
print(f"ROC-AUC: {roc_auc_score(test['burns_tomorrow'], test['risk']):.3f}")
print(f"top 50 riskiest: {top50_hits} of 50 burned the next day")


#----- 5. picture for the readme: spread_model.png -----

import matplotlib.pyplot as plt
from sklearn.inspection import permutation_importance

fig, (left, right) = plt.subplots(1, 2, figsize=(12, 4.5))

#left: how the risk changes as each tree adds its nudge, for one square that burned and one that didn't
burned = test[test["burns_tomorrow"]].nlargest(1, "risk")
not_burned = test[~test["burns_tomorrow"]].sample(1, random_state=1)
for square, label, style in [(burned, "square that burned", "-"), (not_burned, "square that didn't", "--")]:
    risk_after_each_tree = [p[0, 1] for p in model.staged_predict_proba(square[features])]
    left.plot(range(1, len(risk_after_each_tree) + 1), risk_after_each_tree, style, label=label)
left.set_title(f"risk after each of the {model.n_iter_} trees")
left.set_xlabel("number of trees")
left.set_ylabel("fire risk")
left.legend()

#right: scramble one clue at a time and see how much worse the grade gets. bigger drop = more important clue
importance = permutation_importance(model, test[features], test["burns_tomorrow"], scoring="roc_auc", n_repeats=5, random_state=0)
order = np.argsort(importance.importances_mean)
right.barh(np.array(features)[order], importance.importances_mean[order] * 100)
right.set_title("how much each clue matters")
right.set_xlabel("ROC-AUC points lost when the clue is scrambled")

fig.tight_layout()
fig.savefig("spread_model.png", dpi=120)
