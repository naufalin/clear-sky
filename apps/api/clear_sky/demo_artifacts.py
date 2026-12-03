import json

from clear_sky.artifact_tool import (
    CSV_RESULT_ID,
    CSV_RESULT_MARKER,
    HtmlArtifactInput,
    bind_csv_result,
)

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
<!-- date-filter -->
<table>
  <thead><tr><th>Store</th><th>Region</th><th>Sales</th></tr></thead>
  <tbody>
    <tr data-region="North" data-date="2026-11-29"><td>Harbor Store</td><td>North</td><td>240</td></tr>
    <tr data-region="South" data-date="2026-11-30"><td>Valley Store</td><td>South</td><td>180</td></tr>
  </tbody>
</table>
<script>
  const region = document.querySelector("#region");
  const date = document.querySelector("#date");
  function filterRows() {
    for (const row of document.querySelectorAll("tbody tr")) {
      const wrongRegion = region.value !== "All" && row.dataset.region !== region.value;
      const wrongDate = date && date.value !== "All" && row.dataset.date !== date.value;
      row.hidden = wrongRegion || wrongDate;
    }
  }
  region.addEventListener("change", filterRows);
  date?.addEventListener("change", filterRows);
</script>
</html>""",
)


DEMO_CALCULATOR_PROMPT = "Create an interactive calculator"
DEMO_CALCULATOR = HtmlArtifactInput(
    title="Calculator",
    html="""<!doctype html>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Calculator</title>
<style>
  body { margin: 1.5rem; color: #22372c; font: 1rem system-ui; background: #f7faf7; }
  label { display: block; margin-block: .5rem; }
  input, button { font: inherit; }
</style>
<h1>Calculator</h1>
<label>First number <input type="number" id="first" value="0"></label>
<label>Second number <input type="number" id="second" value="0"></label>
<button type="button">Add</button>
<p id="sum" role="status"></p>
<script>
  document.querySelector("button").addEventListener("click", () => {
    const first = Number(document.querySelector("#first").value);
    const second = Number(document.querySelector("#second").value);
    document.querySelector("#sum").textContent = "Sum: " + (first + second);
  });
</script>""",
)

DATE_FILTER = """<label for="date">Date</label>
<select id="date">
  <option>All</option>
  <option>2026-11-29</option>
  <option>2026-11-30</option>
</select>"""


DEMO_CSV_PROMPT = "Create an interactive CSV row count"


def csv_result_artifact(data_json: str) -> HtmlArtifactInput:
    try:
        data = json.loads(data_json)
    except (ValueError, RecursionError):
        data = None
    row_count = (
        isinstance(data, dict)
        and set(data) == {"row_count"}
        and type(data["row_count"]) is int
        and 0 <= data["row_count"] < 2**53
    )
    title = "CSV row count" if row_count else "CSV result"
    label = "row count" if row_count else "JSON"
    output_tag = "p" if row_count else "pre"
    value = (
        'JSON.parse(source.textContent).row_count + " data rows"'
        if row_count
        else "source.textContent"
    )
    artifact = HtmlArtifactInput(
        title=title,
        html=f"""<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>body {{ margin: 1.5rem; color: #22372c; font: 1rem system-ui; }} button {{ font: inherit; }}</style>
<h1>{title}</h1>
<button type="button" aria-controls="csv-value" aria-expanded="false">Show {label}</button>
<{output_tag} id="csv-value" hidden></{output_tag}>
{CSV_RESULT_MARKER}
<script>
  const source = document.getElementById("{CSV_RESULT_ID}");
  const button = document.querySelector("button");
  const output = document.getElementById("csv-value");
  output.textContent = {value};
  button.addEventListener("click", () => {{
    output.hidden = !output.hidden;
    button.textContent = output.hidden ? "Show {label}" : "Hide {label}";
    button.setAttribute("aria-expanded", String(!output.hidden));
  }});
</script>
</html>""",
    )
    return bind_csv_result(artifact.model_dump_json(), data_json)
