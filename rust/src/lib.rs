mod result;
mod result_py;

/// Unwrap one Markdown block without rewriting the query or parsing SPARQL.
fn extract_query(raw: &str) -> Result<&str, &'static str> {
    let query = if let Some(block) = raw.trim().strip_prefix("```") {
        let (label, body) = block
            .split_once('\n')
            .ok_or("Expected a query on a separate line after the opening fence.")?;
        let label = label.trim();
        if !label.is_empty() && !label.eq_ignore_ascii_case("sparql") {
            return Err("Expected a SPARQL or unlabelled code block.");
        }

        let closing = body.lines().next_back().unwrap_or_default();
        if closing.trim_start() != "```" {
            return Err("Expected a closing fence on its own line at the end.");
        }
        // Keep the original line ending just before the closing fence.
        &body[..body.len() - closing.len()]
    } else {
        raw
    };

    if query.trim().is_empty() {
        return Err("Expected a non-empty query.");
    }
    if query
        .lines()
        .any(|line| line.trim_start().starts_with("```"))
    {
        return Err("Expected one code block without surrounding text.");
    }
    Ok(query)
}

/// Parse the full query, resolving prefixed names against its own declarations.
fn validate_query(query: &str) -> Result<(), String> {
    spargebra::SparqlParser::new()
        .parse_query(query)
        .map(|_| ())
        .map_err(|error| {
            let detail = error.to_string();
            // The parser can list many grammar alternatives at the same position.
            let Some((location, expected)) = detail.split_once(": expected ") else {
                return format!("Invalid SPARQL: {detail}");
            };
            if expected.contains("Prefix not found") {
                format!("Invalid SPARQL: undeclared prefix ({location}).")
            } else {
                format!("Invalid SPARQL: syntax error ({location}).")
            }
        })
}

#[pyo3::pymodule]
mod graphrelay_core {
    use pyo3::types::PyDict;
    use pyo3::{Bound, PyResult};

    /// Inspect raw SELECT results without changing the input or executing a query.
    #[pyo3::pyfunction]
    fn inspect_result<'py>(result: &Bound<'py, PyDict>) -> PyResult<Bound<'py, PyDict>> {
        super::result_py::report(result)
    }

    use pyo3::exceptions::PyValueError;

    /// Return the version of the compiled Rust library.
    #[pyo3::pyfunction]
    fn version() -> &'static str {
        env!("CARGO_PKG_VERSION")
    }

    /// Check SPARQL syntax and prefix declarations without executing the query.
    #[pyo3::pyfunction]
    fn validate_query(query: &str) -> PyResult<()> {
        super::validate_query(query).map_err(PyValueError::new_err)
    }

    /// Extract plain SPARQL or a single fenced query. Syntax checks run separately.
    #[pyo3::pyfunction]
    fn extract_query(raw: &str) -> PyResult<&str> {
        super::extract_query(raw).map_err(PyValueError::new_err)
    }
}

#[cfg(test)]
mod tests {
    use super::{extract_query, validate_query};

    #[test]
    fn validates_declared_prefixes_and_ignores_text_in_literals_and_comments() {
        let query = r#"PREFIX ex: <https://example.org/>
            SELECT ?s WHERE { ?s ex:name "missing:name" } # unused:prefix"#;
        assert_eq!(validate_query(query), Ok(()));
    }

    #[test]
    fn reports_undeclared_prefixes_and_syntax_errors() {
        let error = validate_query("SELECT ?s WHERE { ?s ex:name ?o }").unwrap_err();
        assert!(error.contains("undeclared prefix"), "{error}");
        let error = validate_query("SELECT * WHERE { ?s ?p ?o").unwrap_err();
        assert!(
            error.contains("syntax error") && error.contains("1:"),
            "{error}"
        );
    }

    #[test]
    fn preserves_plain_query_and_inline_backticks() {
        let raw = "  SELECT * WHERE { ?s ?p \"München ```\" }\n\n";
        assert_eq!(extract_query(raw), Ok(raw));
    }

    #[test]
    fn preserves_query_text_inside_one_block() {
        let query = "\r\n  SELECT * WHERE { ?s ?p ?o }  \r\n";
        for label in ["", "sparql", "SPARQL", "Sparql"] {
            let raw = format!("\n  ```{label} \r\n{query}  ```\r\n");
            assert_eq!(extract_query(&raw), Ok(query));
        }
    }

    #[test]
    fn rejects_empty_or_malformed_blocks() {
        for raw in [
            "",
            "  \n",
            "```\n```",
            "```sparql\n  \n```",
            "```sql\nSELECT 1\n```",
            "```sparql\nSELECT * WHERE {}",
            "```sparql\nSELECT * WHERE {}```",
            "SELECT * WHERE {}\n```",
        ] {
            assert!(extract_query(raw).is_err(), "{raw:?}");
        }
    }

    #[test]
    fn rejects_explanations_and_multiple_blocks() {
        let block = "```sparql\nSELECT * WHERE {}\n```";
        for raw in [
            format!("Here is the query:\n{block}"),
            format!("{block}\nExplanation"),
            format!("{block}\n{block}"),
        ] {
            assert!(extract_query(&raw).is_err(), "{raw:?}");
        }
    }
}
