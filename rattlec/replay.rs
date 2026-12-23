// Deterministic scheduler for two finite workers on real SeqCst AtomicU32s.
use std::sync::atomic::{AtomicU32 as Word, Ordering};
use std::sync::{Condvar, Mutex};

static PLAN: std::sync::LazyLock<Vec<usize>> = std::sync::LazyLock::new(|| {
    std::env::args()
        .skip(2)
        .map(|x| x.parse().unwrap())
        .collect()
});
static CURSOR: Mutex<usize> = Mutex::new(0);
static READY: Condvar = Condvar::new();
std::thread_local! { static WORKER: std::cell::Cell<usize> = const { std::cell::Cell::new(2) }; }

struct AtomicU32(Word);
impl AtomicU32 {
    const fn new(value: u32) -> Self {
        Self(Word::new(value))
    }
    fn step<T>(&self, run: impl FnOnce(&Word) -> (T, &'static str)) -> T {
        let mut i = CURSOR.lock().unwrap();
        let worker = WORKER.with(|w| w.get());
        while *i < PLAN.len() && PLAN[*i] != worker {
            i = READY.wait(i).unwrap();
        }
        assert!(*i < PLAN.len(), "unplanned atomic operation");
        let (value, op) = run(&self.0);
        println!("{} {} {} {:?}", worker, op, word_name(self), snapshot());
        *i += 1;
        if *i == PLAN.len() && std::env::args().nth(1).as_deref() == Some("prefix") {
            // An infinite worker has no join point. End only this child process.
            std::io::Write::flush(&mut std::io::stdout()).unwrap();
            std::process::exit(0);
        }
        READY.notify_all();
        value
    }
    fn load(&self, o: Ordering) -> u32 {
        self.step(|w| (w.load(o), "load"))
    }
    fn store(&self, v: u32, o: Ordering) {
        self.step(|w| (w.store(v, o), "store"))
    }
    fn fetch_add(&self, v: u32, o: Ordering) -> u32 {
        self.step(|w| (w.fetch_add(v, o), "fetch_add"))
    }
    fn swap(&self, v: u32, o: Ordering) -> u32 {
        self.step(|w| (w.swap(v, o), "swap"))
    }
    fn compare_exchange(&self, a: u32, b: u32, ok: Ordering, fail: Ordering) -> Result<u32, u32> {
        self.step(|w| {
            let result = w.compare_exchange(a, b, ok, fail);
            (result, if result.is_ok() { "acquire" } else { "retry" })
        })
    }
}

mod thread {
    pub fn join<A: Send, B: Send>(
        left: impl FnOnce() -> A + Send,
        right: impl FnOnce() -> B + Send,
    ) -> (A, B) {
        std::thread::scope(|s| {
            let l = s.spawn(move || {
                super::WORKER.with(|w| w.set(0));
                left()
            });
            let r = s.spawn(move || {
                super::WORKER.with(|w| w.set(1));
                right()
            });
            (l.join().unwrap(), r.join().unwrap())
        })
    }
}

fn main() {
    println!("initial {:?}", snapshot());
    let _ = worker_main();
    assert_eq!(*CURSOR.lock().unwrap(), PLAN.len());
}
