# Security policy

## Reporting a vulnerability

Please report suspected vulnerabilities privately — do not open a public
issue with exploit details or sensitive data.

- Use GitHub's private vulnerability reporting on this repository
  (**Security → Report a vulnerability**), or
- Open a minimal public issue that says a security problem exists,
  without details, and wait for contact instructions.

## Handling real data responsibly

CDR data is highly sensitive (identifiers, locations, communication
metadata). Therefore:

- **Never attach real call-detail records, tower data, or exports to an
  issue, PR, or discussion** — use only the bundled synthetic sample data
  (`sample_cdr_data.csv`, `sample_tower_data.csv`).
- HTML case reports and hash-verified evidence exports can contain
  personal data; treat generated files as evidence, store and share them
  accordingly.
- Run the app locally; do not expose the Streamlit server beyond
  localhost unless you have added your own authentication and TLS.

## Scope

Reports about the sample data, the analysis logic, report generation,
and dependency vulnerabilities in `requirements.txt` are in scope.
