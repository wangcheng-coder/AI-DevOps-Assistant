import pytest

from devops_assistant.analyze import analyze_log


@pytest.mark.parametrize("meta", [
    "title=Types,line=14,col=2,file=src/my module.ts",
    "file=src/my module.ts,col=2,endLine=17,line=14",
])
def test_location_is_independent_of_property_order(meta):
    assert {"path": "src/my module.ts", "line": 14} in analyze_log(
        f"::error {meta}::wrong type"
    )["files"]


def test_message_text_is_not_location_metadata():
    assert not analyze_log("::error title=Build::file=src/main.ts,line=14")["files"]
