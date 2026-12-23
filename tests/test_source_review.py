import hashlib
import json

import pytest

from tools.certify.source_review import verify_source_review


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def review_workspace(tmp_path):
    source = tmp_path / "app.py"
    source.write_text("original\n")
    baseline = tmp_path / "original-baseline.json"
    baseline.write_text(json.dumps({"files": [{"path": "app.py", "sha256": digest(source)}]}))
    before = digest(source)
    source.write_text("targeted fix\n")
    evidence = tmp_path / "regression.json"
    evidence.write_text('{"result": "recorded test evidence"}')
    review = tmp_path / "fix-review.json"
    review.write_text(json.dumps({"format": 1, "original_baseline_sha256": digest(baseline),
        "changes": [{"path": "app.py", "before_sha256": before,
                     "after_sha256": digest(source), "reason": "Observed connection starvation"}],
        "evidence": [{"path": "regression.json", "sha256": digest(evidence)}]}))
    return tmp_path, baseline, review


def test_original_baseline_stays_immutable_and_fix_is_explicit(review_workspace):
    root, baseline, review = review_workspace
    before = baseline.read_bytes()
    result = verify_source_review(root, baseline, review)
    assert result["status"] == "ORIGINAL_BASELINE_PLUS_REVIEWED_FIX"
    assert result["unchanged_files"] == 0
    assert set(result["reviewed_changes"]) == {"app.py"}
    assert baseline.read_bytes() == before


def test_changes_without_review_are_rejected(review_workspace):
    root, baseline, _ = review_workspace
    with pytest.raises(ValueError, match="without an explicit review"):
        verify_source_review(root, baseline)


@pytest.mark.parametrize("mutation", ["source", "evidence", "baseline", "extra_entry"])
def test_unreviewed_or_stale_inputs_are_rejected(review_workspace, mutation):
    root, baseline, review = review_workspace
    if mutation == "source":
        (root / 'app.py').write_text('unreviewed later modification')
    elif mutation == "evidence":
        (root / 'regression.json').write_text('changed test result')
    elif mutation == "baseline":
        baseline.write_text(baseline.read_text() + '\n')
    else:
        data = json.loads(review.read_text())
        data['changes'].append({**data['changes'][0], 'path': 'unrelated.py'})
        review.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        verify_source_review(root, baseline, review)


def test_evidence_cannot_escape_workspace(review_workspace):
    root, baseline, review = review_workspace
    data = json.loads(review.read_text())
    data['evidence'][0]['path'] = '../outside.json'
    review.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="unsafe review path"):
        verify_source_review(root, baseline, review)
