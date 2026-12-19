# Assay-to-cell potency benchmark

A static explorer for 75 assay pairs from 37 source papers. It displays each reviewed reference reason and paper citation beside the exact model-bound system and user messages and the original saved reply text. Select a case, ablation, model, and repetition for a shareable link. The two response types can be viewed side by side or individually.

| Ablations | Proposed reasons, saved / scheduled | Selected reasons, saved / scheduled |
| --- | ---: | ---: |
| Original six | 7,731 / 8,100 | 8,100 / 8,100 |
| Additional SMILES and assay methods | 1,350 / 1,350 | 1,350 / 1,350 |
| Total | 9,081 / 9,450 | 9,450 / 9,450 |

The initial view shows both response types under I1_A1. The ablation control can restrict the explorer to the original six. Generated prompts are shared across a case's models and repetitions. Selection prompts preserve the candidate list and position IDs for each repetition. The browser shows the candidate text for recovered selections. Downloads contain one run's exact messages and saved response text in JSON.

The site shows semantic Hit@1/3/5 and individual rank judgments from the final generation and selection exports. Selection also shows exact-reference Hit@k, including recovered replies. Model and ablation rates use all scheduled responses. All 7,731 original generated and 9,450 selected replies are judged. The 1,350 generated SMILES_A1 replies have no judgment export. Run downloads include rank rationales and hit flags.

## Preview

From this directory, run:

```sh
python3 -m http.server 8000 --bind 127.0.0.1 --directory dist
```

Open [the local preview](http://127.0.0.1:8000/). The small case index loads first, followed by the selected case's data. The static files also work under a GitHub Pages repository subpath.

## Publish with GitHub Pages

Put the contents of this directory at the root of the destination repository, including the hidden `.github/` directory. Select **GitHub Actions** in the repository's **Settings → Pages → Build and deployment → Source**. Push to `main` or start the **Publish potency benchmark** workflow manually. The workflow verifies the exported data and deploys `dist/`. [GitHub Pages workflow documentation](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages)

## Rebuild and verify

`python3 build_data.py` regenerates `dist/data/` from the adjacent research directories. Use Slurm for a full rebuild on the project cluster. The exporter joins the original frozen Part 1, B04, and Part 2 request releases, the final Gemini continuation inventory, and the two December releases. It checks the request hashes for the full matrix and checks the historical saved text against source hashes. Case data publishes the reviewed reason and bibliographic metadata along with the exact messages, verbatim answer text, and original runner status. The static bundle uses no API calls or external dependencies.

`python3 build_data.py --verify` checks the assembled data and prompt hashes without requiring the research checkout. The generated JSON index records the prompt release IDs and source fingerprints.
