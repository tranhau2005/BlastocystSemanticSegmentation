from blastocyst_segmentation.data.manifests import (
    make_group_folds,
    make_patient_splits,
    select_train_fraction,
    specimen_group,
)


def test_specimen_group_joins_related_images():
    assert specimen_group("Blast_PCRM_R12-0268a") == "R12-0268"
    assert specimen_group("Blast_PCRM_R12-0268b") == "R12-0268"


def test_group_folds_never_split_a_specimen():
    ids = [f"R{i:02d}-0001a" for i in range(10)] + [f"R{i:02d}-0001b" for i in range(10)]
    rows = make_group_folds(ids, n_splits=5)
    by_group = {}
    for row in rows:
        by_group.setdefault(row["specimen_group"], set()).add(row["fold"])
    assert all(len(folds) == 1 for folds in by_group.values())


def test_patient_splits_are_disjoint_and_fractions_nested():
    rows = make_patient_splits([f"p{i:03d}" for i in range(40)], seed=7)
    assert {row["split"] for row in rows} == {"train", "val", "test"}
    quarter = select_train_fraction(rows, 0.25)
    half = select_train_fraction(rows, 0.5)
    full = select_train_fraction(rows, 1.0)
    assert quarter < half < full
