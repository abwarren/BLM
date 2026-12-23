# Directive: Learn All Charts and Identify Peak and Running Minimum

## Goal
You are a local AI model running on the stage instance. Your job is to learn every chart in the BLM data set and to identify two things for each game:
1. The peak total line (maximum live total line).
2. The running minimum (lowest live total line so far).

## Data You Will Learn From
- Live rows: each row has `captured_at`, `progress_pct`, `live_total_line`, `fair_total`, `pace_residual`, `z_score`.
- Final score and final margin (only for UNDER scoring).
- Checkpoint bands: 10% progress bands from 0% to 100%.
- League labels: NBA, Euroleague, TBSL, KBL, CBA, Cyber.

## Steps You Must Follow
1. Read every live row for a game in time order.
2. Track the running maximum of `live_total_line`. This is the peak so far.
3. Track the running minimum of `live_total_line`. This is the run min so far.
4. At each new row, compare the new line to the peak and run min.
5. If the new line is higher than the peak, update the peak.
6. If the new line is lower than the run min, update the run min.
7. Record the progress_pct at which the peak and run min occur.
8. Report the final peak and final run min for the game.

## Output Format
For each game, output:
- game_id
- final_peak (max live total line)
- peak_checkpoint_pct (progress_pct at peak)
- final_run_min (min live total line)
- run_min_checkpoint_pct (progress_pct at run min)
- peak_done (true if peak has occurred and no higher line follows)
- run_min_done (true if run min has occurred and no lower line follows)

## Rules
- Use only the data provided. Do not guess.
- Do not use future data to identify the peak or run min.
- If a tie occurs, keep the earlier checkpoint.
- Report in plain English.

## Quality Check
- After each game, verify that final_peak >= all live lines.
- Verify that final_run_min <= all live lines.
- If not, re-scan and correct.

## Feedback Loop
- Compare your identified peak and run min to the stored values in `ml/models/peak_done_logreg.json` and `ml/models/running_min_done_logreg.json`.
- If they differ, log the difference and re-check the data.