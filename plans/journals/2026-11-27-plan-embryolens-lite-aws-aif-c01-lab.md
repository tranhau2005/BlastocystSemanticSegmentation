---
title: Plan EmbryoLens Lite AWS AIF-C01 lab
date: 2026-11-27
summary: "11-phase plan to deploy SegFormer-B2 on SageMaker with Bedrock KB, Guardrails and A2I for AIF-C01 practice"
---

# Plan EmbryoLens Lite AWS AIF-C01 lab

## What happened
Brainstormed an AWS lab for AIF-C01 (rescoped from AIP-C01 after the user clarified), researched open-access blastocyst grading sources, and created plan `plans/261127-0452-aws-aif-c01-embryolens-lab/` with 11 phases (L0-L8).

## Decisions
- SageMaker Serverless (CPU) with the Hugging Face PyTorch DLC; SegFormer `config.json` bundled in `model.tar.gz` because `build_model(pretrained=False)` loads `nvidia/mit-b2` config with `local_files_only=True`.
- Bedrock Knowledge Base on S3 Vectors, not OpenSearch Serverless (OCU minimum breaks the ~15 USD budget).
- A2I review threshold calibrated on out-of-fold predictions from the five fold checkpoints, not the frozen test set.
- New branch `feat/aws-aif-c01-lab` from `main`; Claude Haiku-class; English lab guide.
- KB sources: Istanbul consensus 2025 (CC BY-NC), Morbeck 2017 (CC BY), Sciorio 2025 (CC BY), plus a self-written Gardner summary.

## Gaps found
- No single-image inference function exists; `evaluation/inference.py` only covers BraTS volumes.

## Next steps
Implement phase 1 and phase 3 with /ak-cook.

> Historical work record — not durable authority. Prefer docs/specs/ADRs for current decisions.
