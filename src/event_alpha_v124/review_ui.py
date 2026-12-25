"""Minimal local review page. Parser predictions are not rendered."""

from src.event_alpha_v124.evidence import safe_text


def page(item, evidence, reviewed, remaining, reviewer, token, index, total, summary_html=""):
    link = evidence.get("sec_link") or ""
    link_html = (
        f"<a href='{safe_text(link)}' rel='noreferrer'>Official SEC filing</a>"
        if link
        else "SEC link unavailable"
    )
    table = evidence.get("table_html") or ""
    progress = 0 if total == 0 else int(round(100 * reviewed / total))
    company = item.get("company_name") or item.get("ticker") or ""
    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Event Alpha — Guidance Review</title>
<style>
body {{ font-family: Georgia, serif; margin: 0; background: #f6f4ef; color: #1d1d1d; }}
header {{ display: flex; justify-content: space-between; align-items: center; padding: 16px 24px; background: #1f2933; color: white; }}
.bar {{ height: 8px; background: #d9d3c5; }} .bar span {{ display: block; height: 8px; background: #c9842a; width: {progress}%; }}
main {{ display: grid; grid-template-columns: 1.1fr 0.9fr; gap: 20px; padding: 20px; }}
section {{ background: white; padding: 16px 18px; border: 1px solid #e4dfd4; }}
button, input, select, textarea {{ font: inherit; margin: 4px 0; }}
label {{ display: block; margin: 6px 0; }}
.table-wrap {{ overflow: auto; }}
table {{ border-collapse: collapse; width: 100%; }}
th, td {{ border: 1px solid #ddd; padding: 4px 6px; font-size: 14px; }}
pre {{ white-space: pre-wrap; }}
.meta {{ opacity: 0.85; font-size: 14px; }}
</style></head>
<body>
<header>
  <div>
    <strong>Event Alpha — Guidance Review</strong>
    <div class="meta">Reviewed {reviewed} / {total} · Remaining {remaining}</div>
  </div>
  <div>Reviewer <input id="reviewer" value="{safe_text(reviewer)}"></div>
</header>
<div class="bar"><span></span></div>
<main>
<section>
  <h2>{safe_text(company)}</h2>
  <p>Ticker {safe_text(item.get('ticker'))}</p>
  <p>Filing date {safe_text(item.get('acceptance_timestamp'))}</p>
  <p>Accession {safe_text(item.get('accession_number'))}</p>
  <p>{link_html}</p>
  <p><strong>Heading</strong> {safe_text(evidence.get('heading'))}</p>
  <p><strong>Caption</strong> {safe_text(evidence.get('caption'))}</p>
  <p>{safe_text(evidence.get('previous'))}</p>
  <p><strong>{safe_text(evidence.get('target'))}</strong></p>
  <p>{safe_text(evidence.get('following'))}</p>
  <p>{safe_text(evidence.get('denomination'))}</p>
  {table}
  <p>{safe_text(evidence.get('footnotes'))}</p>
  <p>{safe_text(evidence.get('status'))}</p>
  <details id="doc"><summary>Complete document text</summary><pre>{safe_text(evidence.get('document_text'))}</pre></details>
</section>
<section>
  <form id="review" method="post" action="/save">
    <input type="hidden" name="token" value="{safe_text(token)}">
    <input type="hidden" name="index" value="{index}">
    <input type="hidden" name="reviewer" id="reviewerField" value="{safe_text(reviewer)}">
    <h3>1. What does this document contain?</h3>
    <label><input type="radio" name="classification" value="ANNUAL_REVENUE"> 1 — Annual revenue guidance</label>
    <label><input type="radio" name="classification" value="ANNUAL_EPS"> 2 — Annual diluted EPS guidance</label>
    <label><input type="radio" name="classification" value="BOTH"> 3 — Both revenue and EPS guidance</label>
    <label><input type="radio" name="classification" value="QUARTERLY_ONLY"> 4 — Quarterly guidance only</label>
    <label><input type="radio" name="classification" value="HISTORICAL"> 5 — Historical results / not guidance</label>
    <label><input type="radio" name="classification" value="WITHDRAWAL"> 6 — Guidance withdrawal</label>
    <label><input type="radio" name="classification" value="INSUFFICIENT"> 7 — Insufficient evidence</label>
    <h3>2. What is the guidance action?</h3>
    <label>Action
      <select name="action">
        <option value="CURRENT">Current forecast</option>
        <option value="RAISED">Raised forecast</option>
        <option value="LOWERED">Lowered forecast</option>
        <option value="REAFFIRMED">Reaffirmed forecast</option>
        <option value="PREVIOUS_ONLY">Previous forecast only</option>
        <option value="WITHDRAWN">Withdrawn</option>
        <option value="UNKNOWN">Unknown</option>
      </select>
    </label>
    <h3>3. What fiscal year does it refer to?</h3>
    <label>Fiscal year <input name="fiscal_year"></label>
    <label>Optional period-end date <input name="period_end" placeholder="YYYY-MM-DD"></label>
    <label><input type="checkbox" name="fiscal_unknown" value="YES"> Unknown</label>
    <h3>4. Revenue details, when applicable</h3>
    <label>Low estimate <input name="revenue_low"></label>
    <label>High estimate <input name="revenue_high"></label>
    <label>Point estimate <input name="revenue_point"></label>
    <label>Currency <input name="revenue_currency"></label>
    <label>Units
      <select name="revenue_unit">
        <option value="ACTUAL">actual</option>
        <option value="THOUSAND">thousands</option>
        <option value="MILLION">millions</option>
        <option value="BILLION">billions</option>
      </select>
    </label>
    <label>Scope
      <select name="revenue_scope">
        <option value="CONSOLIDATED">Consolidated</option>
        <option value="SEGMENT">Segment</option>
        <option value="UNKNOWN">Unknown</option>
      </select>
    </label>
    <label><input type="checkbox" name="revenue_unknown" value="YES"> Unknown</label>
    <h3>5. EPS details, when applicable</h3>
    <label>Low estimate <input name="eps_low"></label>
    <label>High estimate <input name="eps_high"></label>
    <label>Point estimate <input name="eps_point"></label>
    <label>Accounting basis
      <select name="eps_basis">
        <option value="GAAP">GAAP</option>
        <option value="ADJUSTED">Adjusted</option>
        <option value="NON_GAAP">Non-GAAP</option>
        <option value="UNSPECIFIED">Unspecified</option>
      </select>
    </label>
    <label>Share basis
      <select name="eps_share">
        <option value="DILUTED">Diluted</option>
        <option value="BASIC">Basic</option>
        <option value="UNSPECIFIED">Unspecified</option>
      </select>
    </label>
    <label>Currency <input name="eps_currency"></label>
    <h3>6. Optional notes</h3>
    <label>Notes <textarea name="notes" rows="3"></textarea></label>
    <label><input type="checkbox" name="confirm" value="YES"> I confirm this locked answer</label>
    <p>
      <button name="status" value="LOCKED">Save and next</button>
      <button name="status" value="DRAFT">Save draft</button>
      <button name="status" value="UNCERTAIN">Skip / uncertain</button>
    </p>
  </form>
  <p><a href="/?i={max(index - 1, 0)}">Previous</a> · <a href="/next">Review remaining</a> · <a href="/finish">Finish and analyze</a></p>
  {summary_html}
</section>
</main>
<script>
const keys = {{"1":"ANNUAL_REVENUE","2":"ANNUAL_EPS","3":"BOTH","4":"QUARTERLY_ONLY","5":"HISTORICAL","6":"WITHDRAWAL","7":"INSUFFICIENT"}};
document.addEventListener("keydown", (event) => {{
  const tag = event.target.tagName;
  if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA") return;
  if (keys[event.key]) {{
    const box = document.querySelector(`input[value="${{keys[event.key]}}"]`);
    if (box) box.checked = true;
  }}
  if (event.key === "Enter") {{
    const confirm = document.querySelector("input[name=confirm]");
    if (confirm) confirm.checked = true;
    document.getElementById("review").requestSubmit();
  }}
  if (event.key === "Escape") {{
    const doc = document.getElementById("doc");
    if (doc) doc.open = false;
  }}
  if (event.key === "ArrowRight") location.href = "/?i={min(index + 1, max(total - 1, 0))}";
  if (event.key === "ArrowLeft") location.href = "/?i={max(index - 1, 0)}";
}});
document.getElementById("reviewer").addEventListener("change", (event) => {{
  document.getElementById("reviewerField").value = event.target.value;
  localStorage.setItem("v124_reviewer", event.target.value);
}});
const saved = localStorage.getItem("v124_reviewer");
if (saved && !document.getElementById("reviewer").value) {{
  document.getElementById("reviewer").value = saved;
  document.getElementById("reviewerField").value = saved;
}}
</script>
</body></html>"""
