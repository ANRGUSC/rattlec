use super::*;

// W may keep taking failed CAS steps while L holds the lock. Fair scheduling
// alone therefore permits an infinite execution with no grant.
fn lock() -> Value {
    json!({
        "threads":["L","W"], "complete":true, "initial":0,
        "states":[
            {"label":"free", "props":["req_W"]},
            {"label":"held", "props":["req_W"]},
            {"label":"served", "props":["grant_W"]}
        ],
        "edges":[
            {"from":0, "to":1, "thread":"L", "action":"acquire_L"},
            {"from":0, "to":2, "thread":"W", "action":"acquire_W"},
            {"from":1, "to":0, "thread":"L", "action":"release_L"},
            {"from":1, "to":1, "thread":"W", "action":"failed_W"}
        ]
    })
}

fn evaluate(graph: Value, command: &str) -> Result<(u8, Value)> {
    let m = System::parse(&graph.to_string())?;
    let opts = options(command.split_whitespace().map(String::from))?;
    check(&m, &opts)
}

#[test]
fn fairness_on_scheduling_and_success_are_different() {
    for fair in ["weak", "strong"] {
        let args = format!("graph.json --response req_W grant_W --fair {fair}");
        let (status, report) = evaluate(lock(), &args).unwrap();
        assert_eq!(status, 1);
        assert_eq!(report["replayed"], true);
        let cycle = report["cycle"].as_array().unwrap();
        for thread in ["L", "W"] {
            assert!(cycle.iter().any(|e| e["thread"] == thread));
        }
        let stronger = format!("{args} --strong-action acquire_W");
        assert_eq!(evaluate(lock(), &stronger).unwrap().0, 0);
    }
}

#[test]
fn intermittent_scheduling_requires_strong_fairness() {
    let mut model = lock();
    model["edges"].as_array_mut().unwrap().pop();
    let weaker = "graph.json --eventually grant_W --fair weak";
    let stronger = "graph.json --eventually grant_W --fair strong";
    assert_eq!(evaluate(model.clone(), weaker).unwrap().0, 1);
    assert_eq!(evaluate(model, stronger).unwrap().0, 0);
}

#[test]
fn terminal_completion_has_no_real_action() {
    let mut model = lock();
    model["initial"] = json!(2);
    let (code, report) = evaluate(model, "graph.json --eventually req_W").unwrap();
    assert_eq!(code, 1);
    assert_eq!(report["cycle"][0]["from"], 2);
    assert_eq!(report["cycle"][0]["action"], "stutter");
    assert!(report["cycle"][0]["edge"].is_null());
}

#[test]
fn incomplete_or_malformed_models_cannot_pass() {
    let args = "graph.json --eventually grant_W";
    let mut m = lock();
    m["complete"] = json!(false);
    assert!(evaluate(m, args).is_err());
    let mut m = lock();
    m["edges"][0]["to"] = json!(3);
    assert!(evaluate(m, args).is_err());
    let mut m = lock();
    m["edges"][0]["thread"] = json!("X");
    assert!(evaluate(m, args).is_err());
    assert!(evaluate(lock(), "graph.json --response typo grant_W").is_err());
    assert!(evaluate(lock(), "graph.json --eventually grant_W --strong-action typo").is_err());
}

#[test]
fn replay_rechecks_the_property_and_fairness() {
    let m = System::parse(&lock().to_string()).unwrap();
    let opts = options(["input", "--eventually", "grant_W"].map(String::from).into_iter()).unwrap();
    let (_, report) = check(&m, &opts).unwrap();
    let path = env::temp_dir().join(format!("rattlec-check-{}.json", std::process::id()));
    fs::write(&path, report.to_string()).unwrap();
    let mut again = Options { replay: Some(path.to_string_lossy().into_owned()), ..opts };
    assert_eq!(check(&m, &again).unwrap().0, 1);
    again.actions.push("acquire_W".into());
    assert!(check(&m, &again).is_err());
    again.actions.clear();
    again.goal = "req_W".into();
    assert!(check(&m, &again).is_err());
    fs::remove_file(path).unwrap();
}

#[test]
fn safety_covers_initial_and_terminal_states_without_fairness_filters() {
    let args = "graph.json --always safe";
    let mut graph = lock();
    for state in graph["states"].as_array_mut().unwrap() {
        state["props"] = json!(["safe"]);
    }
    assert_eq!(evaluate(graph.clone(), args).unwrap().0, 0);
    for index in 0..3 {
        let mut bad = graph.clone();
        bad["states"][index]["props"] = json!([]);
        let (code, report) = evaluate(bad, args).unwrap();
        assert_eq!(code, 1);
        assert_eq!(report["replayed"], true);
    }
    assert!(evaluate(graph.clone(), "g --always safe --fair strong").is_err());
    assert!(evaluate(graph, "g --always unknown").is_err());
}
