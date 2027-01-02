use crate::result::{Finding, Projection};
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};

fn field<'py>(object: &Bound<'py, PyDict>, key: &str) -> Option<Bound<'py, PyAny>> {
    object.get_item(key).ok()?
}

fn inspect(result: &Bound<'_, PyDict>) -> Option<Finding> {
    if result.contains("boolean").ok()? {
        return None;
    }
    let head = field(result, "head")?.cast_into::<PyDict>().ok()?;
    let vars = field(&head, "vars")?.cast_into::<PyList>().ok()?;
    let names = vars.extract::<Vec<String>>().ok()?;
    let mut projection = Projection::new(&names)?;
    let results = field(result, "results")?.cast_into::<PyDict>().ok()?;
    let rows = field(&results, "bindings")?.cast_into::<PyList>().ok()?;
    for row in rows.iter() {
        for (key, term) in row.cast::<PyDict>().ok()?.iter() {
            let term = term.cast::<PyDict>().ok()?;
            let datatype = field(term, "datatype");
            let language = field(term, "xml:lang");
            projection.bind(
                key.extract::<&str>().ok()?,
                field(term, "type")?.extract::<&str>().ok()?,
                field(term, "value")?.extract::<&str>().ok()?,
                datatype
                    .as_ref()
                    .map(|v| v.extract::<&str>())
                    .transpose()
                    .ok()?,
                language
                    .as_ref()
                    .map(|v| v.extract::<&str>())
                    .transpose()
                    .ok()?,
            )?;
        }
    }
    Some(projection.finish(rows.len()))
}

pub fn report<'py>(result: &Bound<'py, PyDict>) -> PyResult<Bound<'py, PyDict>> {
    let py = result.py();
    let report = PyDict::new(py);
    let issues = PyList::empty(py);
    let (status, code, message, variables) = match inspect(result).unwrap_or(Finding::InvalidResult)
    {
        Finding::Ok => ("ok", "", "", vec![]),
        Finding::InvalidResult => (
            "error",
            "invalid_result",
            "Expected SPARQL SELECT results.",
            vec![],
        ),
        Finding::EmptyResult => (
            "info",
            "empty_result",
            "The query returned no rows.",
            vec![],
        ),
        Finding::UnboundColumns(names) => (
            "warning",
            "unbound_columns",
            "No row binds the listed variables.",
            names,
        ),
    };
    if status != "ok" {
        let issue = PyDict::new(py);
        issue.set_item("code", code)?;
        issue.set_item("severity", status)?;
        issue.set_item("variables", variables)?;
        issue.set_item("message", message)?;
        issues.append(issue)?;
    }
    report.set_item("stage", "result")?;
    report.set_item("status", status)?;
    report.set_item("issues", issues)?;
    Ok(report)
}
