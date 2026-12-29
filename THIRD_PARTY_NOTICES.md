# Third-Party Notices

## Transept-AI/translation-judges
- **Source:** https://github.com/Transept-AI/translation-judges
- **Author:** Vitalii Vlasiuk (2026)
- **Licenses:** MIT License (code), Creative Commons Attribution 4.0 International — CC BY 4.0 (prompts & documentation)
- **Usage in Shaula:** The source-blind reading judges (`editor`, `friction_demanding`, `friction_avid`, `reader_mirror`), dual-run consensus `meaning` judge, copy-edit separation, exact-quote verification, and LAIT-calibrated reading-score formula in `src/shaula/eval/transept.py` are adapted for Literary Arabic from `Transept-AI/translation-judges` (with calibration constants from LAIT, Ferstler et al. 2026, arXiv:2606.26040).

## hydropix/TranslateBooksWithLLMs (Benchmark Reference Only — Not Included)
- **License:** AGPL-3.0
- **Usage:** No code from `hydropix/TranslateBooksWithLLMs` is copied or bundled into Shaula. It is used solely in an isolated, gitignored directory (`inbox/competitors/`) for head-to-head benchmark evaluation.
