# Los-Angles-Wildfire-Protection


**Features:**

la_fires_v1.py (the basic fire map) Version 1

Maps out the following fires:
Palisades (Both from January)
Eaton
Using NASA FIRMS satellite fire dots Jan 7-31, 2025 
(Data: NASA FIRMS VIIRS S-NPP archive, LA County, 2012–2024)
Pulled in 5-day chunks through the API
Has a box  which is just around those two fires.

la_fire_risk_map (the risk map + ML model) Version 2
Includes: 
Neigbor_fires

Every vegetation fire in all of LA Count=y rather than specific fires.
Data: NASA’s archive CSV (fire_archive_SV-C2_814977.csv), Jan 2012 → Dec 2024, 13 years.

  Part	    Years	       Why
Not used|	2012	 |No earlier history
Train	|2013–2021	 |The model learns from these
Test	|2022–2024   |Years it has never seen, so this is its real grade
End Test| (later)	 |2025	Would it have flagged Eaton and Palisades?

**Inpediments:**

**Machine Learning:**
First model scored 0 of 628 fires caught in 2022–2024 (the “always says no” problem)
Second attempt with class_balance="tutor", caught 210 fires rather than 0
Recall = 210 ÷ (418 + 210) = 33%. It caught 1 in 3 real fires.
Precision = 210 ÷ (15,650 + 210) = 1.3%. When it says “fire,” it’s right about 1 time in 75.
**Conclusion:** col, row, and past fires don't contain enought information to predict a fire.
A model using only lo**cation and pasat fires performed no better than random.
That showed the model needed more information.

**Possible Solution:**
Include Neighbors
Results: 

| Metric        | Without neighbors | With neighbors |
|---------------|-------------------|----------------|
| Fires caught  | 210 of 628        | 203 of 628     |
| Recall        | 33.4%             | 32.3%          |
| Precision     | 1.3%              | 1.4%           |
| False alarms  | 15,650            | 13,968         |

**Result:** Adding neighbor fire history did not meaningfully improve the model.
Fire history alone, a square's own or its neighbors', doesn't predict where
LA fires happen. After an area burns, the brush takes years to grow back, so
recently burned spots are often the least likely to burn again soon.

Include Elevations
Results:

| Metric        | Neighbors only | + Elevation |
|---------------|----------------|-------------|
| Fires caught  | 203 of 628     | 188 of 628  |
| Recall        | 32.3%          | 29.9%       |
| Precision     | 1.4%           | 1.7%        |
| False alarms  | 13,968         | 10,846      |

**Result:** Elevation cut false alarms by 22% by letting the model rule out
the ocean and the flat city. It's the first feature that beat random guessing.

Include Slopes 
Results:

| Metric        | + Elevation | + Slope     |
|---------------|-------------|-------------|
| Fires caught  | 188 of 628  | 144 of 628  |
| Recall        | 29.9%       | 22.9%       |
| Precision     | 1.7%        | 1.3%        |

**Result:** Slope made the model worse, so I removed it. At 1 km resolution,
steep canyons get averaged with flat ground, and slope mostly repeats what
elevation already tells the model.

Not Including row, col
results:

| Metric               | With col/row | Without col/row |
|----------------------|--------------|-----------------|
| Fires caught         | 188 of 628   | 391 of 628      |
| Recall               | 29.9%        | 62.3%           |
| Precision            | 1.7%         | 2.2%            |
| Better than random by| 1.2x         | 1.5x            |

**Result:** Removing the square's location (col/row) made the model much better.
It had been memorizing where fires happened instead of learning why.

**Fixes (tables above are from before these):**
1. CUTOFF picked the flare/landfill squares using 2022-2024 too, which turned 144 real test
   fires into "no fire". Now it only uses years up to 2021, and those squares are dropped.
2. Ocean squares never burn and made the score look better. They're dropped now.

| Metric (2022-2024)  | Result |
|---------------------|--------|
| Recall (top 5%)     | 21.7%  |
| Precision (top 5%)  | 7.3%   |
| Better than random  | 4.3x   |
| ROC-AUC             | 0.610  |

**Result:** the yearly model only roughly knows which areas are riskier. Fires start from sparks
and wind the data doesn't have.

la_fire_spread.py (the spread model) Version 3

Question: a fire is burning next to this square today. Will this square burn tomorrow?
Clues: burning neighbors, their heat (FRP), how many squares are burning today, burned in the
last 30 days, and how much is shrub, grass, buildings (ESA WorldCover 2021, saved as landcover.csv).

| Metric (2022-2024)        | Result                                      |
|---------------------------|---------------------------------------------|
| ROC-AUC                   | 0.915                                       |
| Top 50 riskiest squares   | 24 of 50 burned (random would get about 1)  |

ROC-AUC = pick one square that burned and one that didn't; the model ranks the burned one
higher 91.5% of the time. It is not "right 91.5% of the time".

**How the model works:**
The model (HistGradientBoostingClassifier) is a team of 59 small decision trees. Each tree asks
yes/no questions about the clues, and each new tree fixes some of the mistakes of the ones before it.
Here is the first tree, 3 levels deep. The % is how often squares in that group burned the next day
(2013-2021).

```mermaid
flowchart TD
  A{"Neighbor heat ≤ 87?"} -->|yes| B{"Fire size ≤ 18?"}
  A -->|no| C{"Fire size ≤ 47?"}
  B -->|yes| D{"Burned recently?"}
  B -->|no| E{"Shrub ≤ 22%?"}
  C -->|yes| F{"Shrub ≤ 20%?"}
  C -->|no| G{"Burned recently?"}
  D -->|yes| D1["7.1%"]
  D -->|no| D2["0.4%"]
  E -->|yes| E1["2.5%"]
  E -->|no| E2["9.1%"]
  F -->|yes| F1["2.0%"]
  F -->|no| F2["16.7%"]
  G -->|yes| G1["13.3%"]
  G -->|no| G2["37.0%"]
```
THIS WAS ABSOULTE HELL TO TYPE MANUALLY

![Risk after each tree, and how much each clue matters](spread_model.png)

Left: the risk for one square that burned climbs from 23% to 87% as the trees add up, and the risk
for a square next to a tiny fire in the city sinks from 3% to 0.3%. Right: scrambling a clue and
seeing how much worse the grade gets. Buildings, shrub, and neighbor heat matter most. Burning
neighbors barely matters, because neighbor heat already tells the model almost the same thing.
la_fire_spread.py makes spread_model.png every time it runs.

**Tried wind (removed):** daily wind from Open-Meteo made it slightly worse (ROC-AUC 0.909 to
0.904). One number per day per 25 km is too blurry for short Santa Ana gusts.

**Caveat:** only 104 spreads in the test, mostly 2024. It works in big fire years, not quiet small ones.