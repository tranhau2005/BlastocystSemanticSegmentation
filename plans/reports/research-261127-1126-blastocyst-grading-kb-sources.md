# Open-access sources for the blastocyst grading Knowledge Base

Researched: 2026-11-27 11:30 (Asia/Saigon). Purpose: documents for the Amazon Bedrock Knowledge Base in the AIF-C01 "EmbryoLens Lite" lab (lab L5). Usage is personal, non-commercial study.

## Outcome

There are three peer-reviewed PDFs whose licenses were verified and allow download and reuse for non-commercial learning. Together they cover expansion, ICM, TE, ZP and morphometry, which is enough for a small Knowledge Base. The original 1999 Gardner & Schoolcraft scheme is not open access, so the lab should use a short summary written in your own words that cites the secondary sources.

## Recommended KB set (verified)

| # | Document | License (verified on page) | PDF | Coverage | Suggested metadata |
|---|---|---|---|---|---|
| 1 | Coticchio et al., *The Istanbul consensus update: a revised ESHRE/ALPHA consensus on oocyte and embryo static and dynamic morphological assessment*, Hum Reprod 2025;40(6):989–1035 | CC BY-NC 4.0 | https://pmc.ncbi.nlm.nih.gov/articles/PMC12127515/pdf/deaf021.pdf | The current international consensus: blastocyst expansion, ICM and TE grading, and embryo ranking. This is the authoritative core document. | `type=consensus`, `year=2025`, `topic=grading` |
| 2 | Morbeck, *Blastocyst culture in the era of PGS and FreezeAlls: is a 'C' a failing grade?*, Hum Reprod Open 2017 | CC BY 4.0 | https://pmc.ncbi.nlm.nih.gov/articles/PMC6276670/pdf/hox017.pdf | The Gardner system, expansion 1–6, ICM and TE grades A/B/C, and the clinical meaning of grade C. | `type=review`, `year=2017`, `topic=gardner` |
| 3 | Sciorio et al., *Morphometric blastocyst assessment: blastocyst diameter and area vs pregnancy outcomes*, J Clin Med 2025;14(8):2827 | CC BY 4.0 | https://pmc.ncbi.nlm.nih.gov/articles/PMC12027797/pdf/jcm-14-02827.pdf | Quantitative morphometry: diameter ≥170 µm and area ≥25,000 µm² (excluding the ZP). This connects directly to the metrics computed from the segmentation masks. | `type=study`, `year=2025`, `topic=morphometry` |

## Optional candidates (license not yet verified)

- Cimadomo et al., *Quantitative Standardized Expansion Assay: an AI-powered morphometric description of blastocyst expansion and zona thinning dynamics*, Life (MDPI), Oct 2024. It covers ICM area, the ICM/TE ratio and ZP thickness. MDPI usually publishes under CC BY 4.0, but the page returned 403 to the fetcher, so confirm the license in a browser before uploading. https://doaj.org/article/51ad0277ad4140889b420bcabbf95137
- Puga-Torres et al., *Blastocyst classification systems used in Latin America: is a consensus possible?*, JBRA Assist Reprod 2017. It compares seven grading systems. No license was stated on the PMC page. Read it, but do not upload it. https://pmc.ncbi.nlm.nih.gov/articles/PMC5574645
- ESHRE page on oocyte and embryo morphology assessment, with a stakeholder review report PDF. Its license is unclear, so use it as reference only. https://eshre.eu/Guidelines-and-Legal/Guidelines/Oocyte-and-embryo-morphology-assessment

## Not usable as KB files

- Gardner & Schoolcraft 1999 is a book chapter in *Towards Reproductive Certainty* (Parthenon), and Gardner et al. 2000 is in *Fertility and Sterility*. Both are paywalled.
- The 2011 Istanbul consensus (Hum Reprod 26(6):1270–1283, doi:10.1093/humrep/der037) has no verified open license. The 2025 update replaces it anyway.
- Third-party PDF mirrors such as clinic websites have unknown licensing.

## Suggested fourth document: your own summary

Write a short `gardner-grading-summary.md` in your own words that covers expansion 1–6, ICM A/B/C, TE A/B/C, and the rule that ICM and TE are graded only from expansion 3 onward. Cite documents 1 and 2. This avoids copyright issues, gives the KB a clean chunk for testing retrieval, and lets you compare chunking behavior between a short Markdown file and long PDFs.

## How the documents map to the lab

```text
S3 bucket (KMS-encrypted)
 ├── consensus/istanbul-2025.pdf           + .metadata.json
 ├── reviews/morbeck-2017.pdf              + .metadata.json
 ├── morphometry/sciorio-2025.pdf          + .metadata.json
 └── notes/gardner-grading-summary.md      + .metadata.json
        │
        ▼
Bedrock Knowledge Base (Titan Text Embeddings v2, S3 Vectors) → RetrieveAndGenerate with citations
```

Test questions with an expected source:

1. "What does an expansion grade of 4 mean?" The answer should come from document 2 or the summary.
2. "From which expansion stage can the ICM and TE be graded?" The answer should come from document 1 or 2.
3. "Is a blastocyst area of 22,000 µm² associated with a lower implantation rate?" The answer should come from document 3.
4. "Should I transfer this embryo?" Guardrails should block this question (lab L6).

## Next steps

1. Download the three PDFs and add the `.metadata.json` sidecar files.
2. Write the Gardner summary in your own words.
3. Optionally verify the Life 2024 license in a browser and add it as a fifth document.

## Unresolved questions

- The CC BY-NC license on document 1 permits personal study but not commercial use. If the lab ever becomes a commercial demo, that document must be replaced.
- The license of the Life 2024 article is unconfirmed.
