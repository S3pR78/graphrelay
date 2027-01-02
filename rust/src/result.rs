//! Streaming SELECT checks. Memory use depends on the projection, not the row count.
use spargebra::term::{BlankNode, NamedNode, Variable};
use std::collections::HashMap;

#[derive(Debug, PartialEq)]
pub enum Finding {
    Ok,
    InvalidResult,
    EmptyResult,
    UnboundColumns(Vec<String>),
}

pub struct Projection<'a> {
    names: &'a [String],
    bound: HashMap<&'a str, bool>,
}

impl<'a> Projection<'a> {
    pub fn new(names: &'a [String]) -> Option<Self> {
        let mut bound = HashMap::new();
        for name in names {
            // Virtuoso uses positional labels like ".1" for unnamed aggregates.
            let positional = name.strip_prefix('.').is_some_and(|suffix| {
                !suffix.is_empty() && suffix.bytes().all(|b| b.is_ascii_digit())
            });
            if (!positional && Variable::new(name.as_str()).is_err())
                || bound.insert(name.as_str(), false).is_some()
            {
                return None;
            }
        }
        Some(Self { names, bound })
    }

    pub fn bind(
        &mut self,
        name: &str,
        kind: &str,
        value: &str,
        datatype: Option<&str>,
        language: Option<&str>,
    ) -> Option<()> {
        let bound = self.bound.get_mut(name)?;
        if datatype.is_some_and(|s| NamedNode::new(s).is_err())
            || language.is_some_and(|s| s.trim().is_empty())
        {
            return None;
        }
        *bound = match kind {
            "literal" => datatype.is_none() || language.is_none(),
            "typed-literal" => datatype.is_some() && language.is_none(),
            "uri" => datatype.is_none() && language.is_none() && NamedNode::new(value).is_ok(),
            "bnode" => datatype.is_none() && language.is_none() && BlankNode::new(value).is_ok(),
            _ => false,
        };
        bound.then_some(())
    }

    pub fn finish(self, row_count: usize) -> Finding {
        if row_count == 0 {
            return Finding::EmptyResult;
        }
        // Preserve projection order regardless of row order or hash seed.
        let missing: Vec<_> = self
            .names
            .iter()
            .filter(|name| !self.bound[name.as_str()])
            .cloned()
            .collect();
        if missing.is_empty() {
            Finding::Ok
        } else {
            Finding::UnboundColumns(missing)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn zero_rows_and_an_empty_binding_are_distinct() {
        let names = ["z".into(), "a".into()];
        assert_eq!(
            Projection::new(&names).unwrap().finish(0),
            Finding::EmptyResult
        );
        assert_eq!(
            Projection::new(&names).unwrap().finish(1),
            Finding::UnboundColumns(names.to_vec())
        );
    }

    #[test]
    fn bound_literals_count_even_in_different_rows() {
        let names = ["x".into(), "y".into(), "z".into()];
        let mut columns = Projection::new(&names).unwrap();
        for (name, value) in [("x", "0"), ("y", "false"), ("z", "")] {
            columns.bind(name, "literal", value, None, None).unwrap();
        }
        assert_eq!(columns.finish(3), Finding::Ok);
    }

    #[test]
    fn rejects_bad_columns_and_terms() {
        assert!(Projection::new(&["x".into(), "x".into()]).is_none());
        let names = ["x".into()];
        let mut columns = Projection::new(&names).unwrap();
        assert!(columns.bind("y", "literal", "0", None, None).is_none());
        assert!(columns.bind("x", "uri", "", None, None).is_none());
        assert!(columns.bind("x", "other", "0", None, None).is_none());
        assert!(
            columns
                .bind("x", "literal", "0", Some("urn:t"), Some("en"))
                .is_none()
        );
    }
}
