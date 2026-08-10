import csv

import pytest

torch = pytest.importorskip("torch")

from blastocyst_segmentation.training import TrainingSettings, fit


class TinyDataset(torch.utils.data.Dataset):
    def __len__(self):
        return 2

    def __getitem__(self, index):
        return {
            "image": torch.full((3, 8, 8), float(index)),
            "mask": torch.zeros((3, 8, 8)),
            "id": str(index),
        }


class TinyModel(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.encoder = torch.nn.Conv2d(3, 3, 1)

    def forward(self, images):
        return self.encoder(images)

    def encoder_state_dict(self):
        return self.encoder.state_dict()


def test_completed_training_can_resume_without_duplicate_epochs(tmp_path):
    loader = torch.utils.data.DataLoader(TinyDataset(), batch_size=2)
    settings = TrainingSettings(epochs=2, patience=2, amp=False, resume=True)
    metadata = {"model": "tiny", "fold": 0}

    fit(TinyModel(), loader, loader, tmp_path, settings, metadata)
    fit(TinyModel(), loader, loader, tmp_path, settings, metadata)

    with (tmp_path / "history.csv").open(newline="", encoding="utf-8") as stream:
        history = list(csv.DictReader(stream))
    assert [int(row["epoch"]) for row in history] == [1, 2]


def test_resume_rejects_changed_training_settings(tmp_path):
    loader = torch.utils.data.DataLoader(TinyDataset(), batch_size=2)
    metadata = {"model": "tiny", "fold": 0}
    fit(TinyModel(), loader, loader, tmp_path, TrainingSettings(epochs=1, amp=False), metadata)

    with pytest.raises(ValueError, match="training settings changed"):
        fit(TinyModel(), loader, loader, tmp_path, TrainingSettings(epochs=2, amp=False), metadata)
