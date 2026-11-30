from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

HTML_TOOL_NAME = "create_html_artifact"
MAX_HTML_BYTES = 256_000


class HtmlArtifactInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    html: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]

    @field_validator("title", "html")
    @classmethod
    def valid_text(cls, value: str) -> str:
        if "\x00" in value or len(value.encode("utf-8")) > MAX_HTML_BYTES:
            raise ValueError("The artifact text is invalid or too large.")
        return value


DEMO_PROMPT = "Create an interactive sales dashboard"
DEMO_ARTIFACT = HtmlArtifactInput(
    title="Sales dashboard",
    html="""<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sales dashboard</title>
<style>
  body { margin: 1.5rem; background: #f7faf7; color: #22372c; font: 1rem system-ui; }
  h1 { font-size: 1.4rem; }
  select { font: inherit; padding: .3rem; }
  table { margin-top: 1rem; width: 100%; border-collapse: collapse; text-align: left; }
  th, td { border-bottom: 1px solid #d7e3dc; padding: .5rem; }
</style>
<h1>Sales dashboard</h1>
<label for="region">Region</label>
<select id="region"><option>All</option><option>North</option><option>South</option></select>
<table>
  <thead><tr><th>Store</th><th>Region</th><th>Sales</th></tr></thead>
  <tbody>
    <tr data-region="North"><td>Harbor Store</td><td>North</td><td>240</td></tr>
    <tr data-region="South"><td>Valley Store</td><td>South</td><td>180</td></tr>
  </tbody>
</table>
<script>
  const region = document.querySelector("#region");
  region.addEventListener("change", () => {
    for (const row of document.querySelectorAll("tbody tr")) {
      row.hidden = region.value !== "All" && row.dataset.region !== region.value;
    }
  });
</script>
</html>""",
)
