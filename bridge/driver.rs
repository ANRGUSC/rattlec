// Internal transport. The stateright-frontends client owns stateright/1.
mod model;

use std::io::{self, BufRead, Write};

fn check_name(name: &str) {
    assert!(!name.is_empty() && !name.chars().any(|c| c.is_control() || c == '|' || c == ','));
}

fn emit(line: &mut String, action: &str, state: &[i64], params: &[i64]) {
    let labels = model::labels(state, params);
    for name in &labels {
        check_name(name);
    }
    line.push('\t');
    line.push_str(action);
    line.push('|');
    line.push_str(&state.iter().map(i64::to_string).collect::<Vec<_>>().join(","));
    line.push('|');
    line.push_str(&labels.join(","));
}

fn main() {
    let params: Vec<i64> = std::env::args().skip(1).map(|n| n.parse().unwrap()).collect();
    let mut output = io::stdout().lock();
    for input in io::stdin().lock().lines() {
        let input = input.unwrap();
        let mut fields = input.split_whitespace();
        let mut line = String::from("row");
        match fields.next() {
            Some("initial") => {
                for state in model::initial(&params) {
                    emit(&mut line, "", &state, &params);
                }
            }
            Some("next") => {
                let state: Vec<i64> = fields.map(|n| n.parse().unwrap()).collect();
                for (action, target) in model::next(&state, &params) {
                    check_name(action);
                    emit(&mut line, action, &target, &params);
                }
            }
            _ => panic!("unknown bridge request"),
        }
        writeln!(output, "{line}").unwrap();
        output.flush().unwrap();
    }
}
