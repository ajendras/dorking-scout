# Contributing New TECH_SIGNATURES

This dedicated guide covers how to extend Dork Scout's API-less technology detection by adding new entries to `TECH_SIGNATURES`. The detector is inspired by Wappalyzer but kept lightweight (no external dependencies, ~180 signatures currently). It scans HTML content, HTTP headers, meta tags, and occasionally JavaScript variables.

## Location and Data Structure

All signatures live in **`src/dorkscout/detector.py`** inside the `TECH_SIGNATURES: Dict[str, Dict[str, Any]]` constant.

Typical structure for a technology:

```python
TECH_SIGNATURES = {
    ...
    "ExampleTech": {
        "html": [  # patterns matched against full page HTML (most common)
            r'exampletech\.js',
            r'class=.*example-tech-widget',
            r'<!-- Powered by ExampleTech',
        ],
        "headers": {  # header name -> list of patterns
            "Server": [r'ExampleTech'],
            "X-Powered-By": [r'ExampleTech/?(\d+\.)?\d*'],
            "X-Generator": [r'ExampleTech'],
        },
        "meta": {  # meta tag name -> list of patterns
            "generator": [r'^ExampleTech'],
            "application-name": [r'ExampleTech'],
        },
        # Optional advanced keys supported by detect_technologies():
        # "js": {"ExampleTech": r'/\.version\s*=\s*["\']?(\d+)'},
        # "dom": {".example-tech-class": {"exists": "true"}}
    },
    ...
}
```

- Keys are **exact technology names** (must match those used in `DEFAULT_DORK_DB` and `tech_to_category`).
- Regexes are compiled with `re.IGNORECASE | re.DOTALL`.
- Order matters: more specific patterns first.
- Keep the dict sorted alphabetically by technology name.

After editing, the function `detect_technologies(html: str) -> List[str]` will automatically pick up the new tech.

## Regex Testing Tips

### 1. Interactive Python Testing (recommended starting point)

```bash
python -m pytest -q --tb=no
# or quick one-off:
python -c '
from src.dorkscout.detector import detect_technologies
html = """<html>
  <head><meta name="generator" content="ExampleTech 4.2"></head>
  <script src="https://cdn.exampletech.com/app.js"></script>
</html>"""
print(detect_technologies(html))
'
```

### 2. Use regex101.com (best visual debugging)

- Go to https://regex101.com
- Select **Python** flavor
- Paste a **real** page's HTML (View Source on a site known to use the tech)
- Test your pattern with these flags: `re.IGNORECASE` and `re.DOTALL`
- Iterate until it matches only the desired technology
- Copy the final regex string (without flags)

**Common pitfalls to test for:**
- Overly broad matches (`r'paypal'`) → false positives on many checkout pages
- Missing version suffixes (`r'v1\.js'`) → misses `v1.2.3.js`
- Greedy quantifiers that slow down on large HTML

### 3. Real-World Validation Workflow

1. **Positive test set** (must match):
   - Find 3–5 live sites that actually use the technology (use BuiltWith, Wappalyzer extension, or manual inspection).
   - Fetch their HTML: `curl -s https://example.com > test.html`

2. **Negative test set** (must NOT match):
   - Top 10 unrelated sites (amazon.com, wordpress.com, shopify.com, government sites, etc.).
   - Confirm `detect_technologies()` returns [] or unrelated tech only.

3. **Edge cases**:
   - Minified JS, inline scripts, CSP headers, 404 pages, redirect pages.
   - Sites behind Cloudflare (headers may be altered).

4. **Automated test addition**

Add a dedicated test in `tests/test_search.py`:

```python
def test_detect_exampletech():
    html = '<link rel="stylesheet" href="/assets/exampletech.css">'
    detected = detect_technologies(html)
    assert "ExampleTech" in detected
    assert len(detected) <= 5  # avoid overly broad signatures
```

Run the full detection test suite:

```bash
pytest tests/test_search.py -k "detect_technologies or test_detect" -q
```

### 4. Regex Style Guide

- **Prefer raw strings** (`r'pattern'`)
- **Anchor when possible**: `r'^ExampleTech'` for meta tags
- **Non-capturing groups**: `(?:powered by )?ExampleTech`
- **Version detection** (optional): `r'ExampleTech/(\d+\.)?\d+'` — current code only uses presence, but the regex can capture for future use.
- **Avoid**: `.*` at start/end unless necessary (slow on large pages)
- **Comment each pattern** with source URL or observation:

```python
# Observed on exampletech.com checkout pages and confirmed via headers
r'src=["\']https?://cdn\.exampletech\.com',
```

## Full Contribution Checklist

- [ ] Signature added to `TECH_SIGNATURES` in `detector.py`
- [ ] At least 2 positive real-world sites confirmed
- [ ] No false positives on 5+ unrelated sites
- [ ] New test case added to `tests/test_search.py`
- [ ] Corresponding dork patterns exist in `config.py` (or `dorks.json`) and `tech_to_category` mapping updated
- [ ] `pytest` passes for `test_dorks.py` and `test_search.py`
- [ ] Update this guide if you discovered a new testing technique
- [ ] Open a PR with title `feat(detector): add ExampleTech signature`

## Common Sources for New Signatures

- Wappalyzer's open-source JSON database (https://github.com/AliasIO/wappalyzer/tree/master/src/technologies)
- Observing `curl -I https://target.com` for headers
- Browser DevTools → Network tab → response headers and script sources
- Meta generator tags (`<meta name="generator" content="...">`)
- Unique class names, data attributes, or comments left by the platform

## Advanced Topics

- **Multi-tech pages**: `detect_technologies()` returns a list; order is by appearance in `TECH_SIGNATURES`.
- **Performance**: Signatures run on first 6 domains only in the `/api/search` endpoint. Keep regexes fast.
- **Caching**: Enriched metadata (including tech) is cached 7 days in the SQLite store.
- **Browser Extension**: The `extension/content.js` uses a bundled copy of the same signatures. After merging a PR, the extension should be updated in a follow-up.

## Example: Adding "Braintree"

The existing Braintree entry uses:

```python
"Braintree": {
    "html": [
        r'braintree\.com',
        r'braintree-api',
        r'data-braintree',
    ],
    "headers": {
        "X-BT-SDK": [r'.*'],
    },
},
```

It was validated against real payment pages and does not trigger on generic Stripe or PayPal sites.

---

Contributions that improve detection accuracy are among the highest-impact changes you can make to Dork Scout. Thank you!

For questions open an issue labeled `tech-signature` or comment on the relevant PR.
