"""Every dashboard page must render without an exception or error box, and every control must work, on the
committed development sample, for a normal, a narrow and an empty selection. Full matrix: python -m tests.ui_harness"""
import pytest

from tests import ui_harness as H

SAMPLE_READY = (H.ROOT / "data" / "sample" / "cases.parquet").exists()


@pytest.mark.skipif(not SAMPLE_READY, reason="development sample not available")
@pytest.mark.parametrize("scenario", ["all", "denied_only", "empty"])
@pytest.mark.parametrize("page", H.PAGES)
def test_page_renders_and_controls_work(page, scenario):
    probs, _, _ = H.run_page(page, "sample", H.resolve("sample", scenario), actions=H.INTERACTIONS.get(page))
    assert not probs, "\n".join(probs)
