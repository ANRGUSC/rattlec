//! Check an explicit finite transition system with Stateright-TL.
use serde::Deserialize;
use serde_json::{Value, json};
use stateright::Model;
use stateright::temporal::{Fairness, Formula, Graph, Hop, Limits, Mode, Trace, Verdict};
use std::{collections::HashSet, env, fs, process::ExitCode};

type Result<T> = std::result::Result<T, String>;
type Goal = Formula<usize, usize>;
type Class = Fairness<usize, usize>;

#[derive(Deserialize)]
struct State {
    props: Vec<String>,
    label: String,
}

#[derive(Deserialize)]
struct Transition {
    from: usize,
    to: usize,
    thread: String,
    action: String,
    line: Option<usize>,
    offset: Option<usize>,
    function: Option<String>,
}

#[derive(Deserialize)]
struct System {
    initial: usize,
    states: Vec<State>,
    edges: Vec<Transition>,
    threads: Vec<String>,
    complete: bool,
    source: Option<Value>,
    artifact_sha256: Option<String>,
    contracts: Option<Value>,
    bounds: Option<Value>,
    abstraction: Option<Value>,
    #[serde(default)]
    propositions: Vec<String>,
    #[serde(skip)]
    outgoing: Vec<Vec<usize>>,
}

impl System {
    fn parse(input: &str) -> Result<Self> {
        let mut m: Self = serde_json::from_str(input).map_err(|e| e.to_string())?;
        if !m.complete {
            return Err("incomplete extraction, refusing a temporal verdict".into());
        }
        if m.initial >= m.states.len() {
            return Err("initial state out of range".into());
        }
        let threads: HashSet<_> = m.threads.iter().map(String::as_str).collect();
        if threads.len() != m.threads.len() || threads.contains("") {
            return Err("thread identifiers must be nonempty and distinct".into());
        }
        m.outgoing = vec![vec![]; m.states.len()];
        for (i, edge) in m.edges.iter().enumerate() {
            if edge.from >= m.states.len() || edge.to >= m.states.len() {
                return Err(format!("invalid endpoint on edge {i}"));
            }
            if !threads.contains(edge.thread.as_str()) || edge.action.is_empty() {
                return Err(format!("unknown thread or empty action on edge {i}"));
            }
            m.outgoing[edge.from].push(i);
        }
        Ok(m)
    }

    fn atom(&self, name: &str) -> Result<Goal> {
        let holds: Vec<_> = self.states.iter()
            .map(|s| s.props.iter().any(|p| p == name))
            .collect();
        if !holds.contains(&true) && !self.propositions.iter().any(|p| p == name) {
            return Err(format!("unknown proposition {name}"));
        }
        Ok(Formula::state(name, move |s: &usize| holds[*s]))
    }

    fn assumptions(&self, opts: &Options) -> Result<Vec<Class>> {
        let mut classes = vec![];
        if opts.fair != "none" {
            for thread in &self.threads {
                let taken: Vec<_> = self.edges.iter().map(|e| e.thread == *thread).collect();
                let matches = move |_: &usize, i: &usize, _: &usize| taken[*i];
                let name = format!("sched_{thread}");
                classes.push(if opts.fair == "strong" {
                    Fairness::strong(name, matches)
                } else {
                    Fairness::weak(name, matches)
                });
            }
        }
        for action in &opts.actions {
            let taken: Vec<_> = self.edges.iter().map(|e| e.action == *action).collect();
            if !taken.contains(&true) {
                return Err(format!("unknown action {action}"));
            }
            classes.push(Fairness::strong(
                format!("action_{action}"),
                move |_: &usize, i: &usize, _: &usize| taken[*i],
            ));
        }
        Ok(classes)
    }
}

// State and action identity are original array indices. Self-loops and
// distinct transitions with the same endpoints must remain distinguishable.
impl Model for System {
    type State = usize;
    type Action = usize;
    fn init_states(&self) -> Vec<usize> {
        vec![self.initial]
    }
    fn actions(&self, state: &usize, out: &mut Vec<usize>) {
        out.extend_from_slice(&self.outgoing[*state]);
    }
    fn next_state(&self, state: &usize, action: usize) -> Option<usize> {
        let edge = self.edges.get(action)?;
        (edge.from == *state).then_some(edge.to)
    }
}

const USAGE: &str = "rattlec-check GRAPH.json (--always GOAL | --eventually GOAL | --response REQUEST GRANT) \
    [--fair weak|strong|none] [--strong-action ACTION]... [--replay REPORT.json]";

struct Options {
    path: String,
    request: Option<String>,
    goal: String,
    always: bool,
    fair: String,
    actions: Vec<String>,
    replay: Option<String>,
}

fn options(mut args: impl Iterator<Item = String>) -> Result<Options> {
    let mut next = || args.next().ok_or_else(|| USAGE.to_owned());
    let path = next()?;
    let operator = next()?;
    let always = operator == "--always";
    let request = match operator.as_str() {
        "--response" => Some(next()?),
        "--eventually" | "--always" => None,
        _ => return Err(USAGE.into()),
    };
    let goal = next()?;
    let mut fair = (if always { "none" } else { "weak" }).to_owned();
    let mut actions = vec![];
    let mut replay = None;
    while let Some(arg) = args.next() {
        let value = args.next().ok_or_else(|| USAGE.to_owned())?;
        match arg.as_str() {
            "--fair" if matches!(value.as_str(), "weak" | "strong" | "none") => fair = value,
            "--strong-action" => actions.push(value),
            "--replay" if replay.is_none() => replay = Some(value),
            _ => return Err(USAGE.into()),
        }
    }
    if always && (fair != "none" || !actions.is_empty()) {
        return Err("safety checks require all schedules without fairness filters".into());
    }
    Ok(Options { path, request, goal, always, fair, actions, replay })
}

fn read(path: &str) -> Result<String> {
    fs::read_to_string(path).map_err(|e| format!("{path}: {e}"))
}

fn check(m: &System, opts: &Options) -> Result<(u8, Value)> {
    let goal = m.atom(&opts.goal)?;
    let formula = match &opts.request {
        Some(req) => m.atom(req)?.leads_to(goal),
        None if opts.always => goal.always(),
        None => goal.eventually(),
    };
    let classes = m.assumptions(opts)?;
    let g = Graph::explore(m, Mode::Terminal, Limits::default()).map_err(|e| format!("{e:?}"))?;
    let mut report = json!({
        "mode": "Terminal",
        "operator": if opts.always { "always" } else if opts.request.is_some() { "response" } else { "eventually" },
        "artifact_sha256": m.artifact_sha256, "contracts": m.contracts,
        "request": opts.request, "goal": opts.goal,
        "fair": opts.fair, "threads": m.threads, "strong_actions": opts.actions,
        "initial": m.initial, "stats": g.stats(),
        "source": m.source, "bounds": m.bounds, "abstraction": m.abstraction,
    });
    if let Some(req) = &opts.request {
        report["request_reachable"] = json!(g.states().iter().any(|s| m.states[*s].props.contains(req)));
    }
    let saved = opts.replay.as_deref().map(read).transpose()?;
    let verdict = if let Some(data) = saved {
        let previous: Value = serde_json::from_str(&data).map_err(|e| e.to_string())?;
        let trace: Trace = serde_json::from_value(previous["trace"].clone()).map_err(|e| e.to_string())?;
        Verdict::Violated(trace)
    } else {
        g.check(&formula, &classes)
    };
    match verdict {
        Verdict::Verified => {
            report["verdict"] = json!("Verified");
            Ok((0, report))
        }
        Verdict::Violated(trace) => {
            if !g.replay(&trace) || !g.fair(&trace, &classes) || g.holds(&trace, &formula) != Some(false) {
                return Err("lasso failed graph replay, fairness or formula validation".into());
            }
            let render = |part: &[Hop]| -> Vec<Value> {
                part.iter().map(|&(s, slot)| {
                    let edge = &g.edges(s)[slot];
                    let from = g.states()[s];
                    let to = g.states()[edge.to];
                    let original = edge.action.map(|i| &m.edges[i]);
                    json!({
                        "from": from, "to": to, "edge": edge.action,
                        "source": m.states[from].label, "target": m.states[to].label,
                        "thread": original.map(|e| &e.thread),
                        "line": original.and_then(|e| e.line),
                        "offset": original.and_then(|e| e.offset),
                        "function": original.and_then(|e| e.function.as_deref()),
                        "action": original.map_or("stutter", |e| e.action.as_str()),
                    })
                }).collect()
            };
            report["trace"] = json!(trace);
            report["prefix"] = json!(render(&trace.prefix));
            report["cycle"] = json!(render(&trace.cycle));
            report["replayed"] = json!(true);
            report["verdict"] = json!("Violated");
            Ok((1, report))
        }
        other => Err(format!("{other:?}")),
    }
}

fn run() -> Result<(u8, Value)> {
    let opts = options(env::args().skip(1))?;
    let m = System::parse(&read(&opts.path)?)?;
    check(&m, &opts)
}

fn main() -> ExitCode {
    let (code, report) = run().unwrap_or_else(|reason| {
        (2, json!({"verdict":"Inconclusive", "reason": reason}))
    });
    println!("{report}");
    ExitCode::from(code)
}

#[cfg(test)]
mod tests;
