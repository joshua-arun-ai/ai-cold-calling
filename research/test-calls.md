# Test calls (issues #3 and #4)

Test calls only go to people who have agreed first, and their numbers go on `CONSENTED_NUMBERS`.

## Scripts

Each script lives in `engine/scripts/` as YAML so every stack runs the same one.

- `restaurant_cafe.yaml`: pitching AI automation to a café or restaurant owner, goal is booking a meeting
- `music_school.yaml`: calling a parent who asked about at-home piano lessons for their child

## Scoring sheet

Score each call 1 to 5. Add a row to `research/scores.csv`.

| Field | What it means |
|-------|---------------|
| latency | 5 = replies feel instant, 1 = awkward pauses |
| voice | 5 = natural British voice, 1 = obviously robotic |
| interruptions | 5 = handles being talked over, 1 = talks over the person |
| on_script | 5 = stays on goal and handles objections, 1 = goes off track |

## Running the 20 calls

1. Print the call order: `python -m engine.testplan --out research/test-plan.csv`. It spreads the calls evenly across Pipecat, LiveKit and Vapi, swaps tester each round, and never runs the same stack twice in a row, so the stack tested last does not look better just because the testers have warmed up. Scripts still marked TODO are left out until they are written.
2. After each call, log it straight away so nothing is lost:

   ```
   python -m engine.scoring add --stack pipecat --llm claude --script restaurant_cafe \
       --tester alex --latency 4 --voice 3 --interruptions 4 --on-script 5 --notes "paused after objection"
   ```

   It refuses scores outside 1 to 5, unknown stacks and scripts that do not exist, so the sheet stays clean. Stacks are `pipecat`, `livekit` and `vapi`.
3. `python -m engine.scoring` shows averages per stack and model.
4. `python -m engine.scoring decide` puts each stack's average next to its cost a minute (calling UK mobiles, from `engine/costs.py`) and makes a pick once every stack has at least 5 scored calls:
   - if the best stack leads the next by 0.3 or more overall, it wins;
   - if not, the cheapest of the close ones wins, because the calls could not tell them apart.

   Use `--to landline` for landline prices or `--min-calls` to change the bar. The pick is a suggestion; listen back to the calls before you commit.
