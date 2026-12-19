# Rust Lifetimes

A lifetime annotation does not change how long anything lives. It tells the compiler how the lifetimes of references relate. `fn longest<'a>(x: &'a str, y: &'a str) -> &'a str` says the result lives no longer than the shorter of the two inputs.

Elision rules cover most functions: one input reference gives its lifetime to the output, and `&self` methods give self's lifetime to the output.

A struct that holds a reference needs a lifetime parameter. When fighting the borrow checker over a struct, it is often easier to own the data with `String` or `Rc` than to thread lifetimes everywhere.
