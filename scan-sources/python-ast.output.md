# Python ast output - what it gives back and what codegraph uses

<!-- Generated from python-ast.output.yaml by `uv run cg-scan-sources render`. Do not edit. -->

**Version described:** Python 3.13.18 (CPython, uv-managed); module ast  
**Checked against:** codegraph@2f4c22c, 2026-12-15  
**Run by:** `cg-extract-py`, `cg-lift-boundaries`  
**Upstream:** [ast - Abstract syntax trees (Python 3.13 documentation)](https://docs.python.org/3.13/library/ast.html); [Doc/library/ast.rst at v3.13.18](https://github.com/python/cpython/blob/v3.13.18/Doc/library/ast.rst); [Parser/Python.asdl at v3.13.18 (the abstract grammar)](https://github.com/python/cpython/blob/v3.13.18/Parser/Python.asdl)

ast.parse gives back a tree of node objects, one class per construct of Python's abstract grammar (Parser/Python.asdl). Each class derives from an abstract one that says what it is (stmt, expr, pattern, ...), has the fields its grammar line declares, and statements and expressions carry their source span. This page lists every class, attribute and helper the module offers at this version, with the Python documentation's one-line meaning and the class's own grammar line, and splits them into what the watched code consumes (and which fact schema elements that feeds) and what it leaves unread. "Consumed" means the code names the class (ast.X), the attribute (.x) or the helper: walks still pass through every node, so a class not consumed is seen but not told apart. Which fields of a node are read is not tracked here. The records cg-extract-py writes (pymod, pyclass, pyfunc, pycall, pyattr, pyfield, pyret, pyblock, pyflow, pyerror, imports edges) are described in its module docstrings.

Set up or read in: `packages/extract-py/src/codegraph_extract_py/__init__.py`, `packages/extract-py/src/codegraph_extract_py/flow.py`, `packages/extract-py/src/codegraph_extract_py/receivers.py`, `packages/boundaries/src/codegraph_boundaries/csg.py`

| Group | Offered | Consumed |
|---|---|---|
| [Node classes](#node-classes) | 131 | 56 |
| [Location and other attributes of every node](#node-attributes) | 7 | 3 |
| [Helper functions and classes](#helpers) | 14 | 5 |

<a id="node-classes"></a>

## Node classes

Every class of the tree. Category is the abstract class it derives from; abstract ones are never produced; deprecated ones remain importable but the parser no longer produces them. The line under each meaning is its grammar line (?, optional; *, a list).

Offered by: module ast (classes from the C module _ast, generated from Parser/Python.asdl)

### Consumed (56)

| Element | Meaning | Used for | Feeds | In |
|---|---|---|---|---|
| `AST` | This is the base of all AST node classes. | Type annotation only (csg.py) |  | csg.py |
| `AnnAssign` | An assignment with a type annotation.<br>`AnnAssign(expr target, expr annotation, expr? value, int simple)` | Class-body define writes and origins of annotated names | code:py_writes | __init__.py, receivers.py |
| `Assign` | An assignment.<br>`Assign(expr* targets, expr value, string? type_comment)` | Assignment targets: class-body define writes, origins of local names; csg.py finds reserved = (...) | code:py_writes | __init__.py, csg.py, receivers.py |
| `AsyncFor` | async for loops and async with context managers.<br>`AsyncFor(expr target, expr iter, stmt* body, stmt* orelse, string? type_comment)` | Control flow (flow.py): where a basic block ends and which edges leave it (pyblock, pyflow); loop variable origins | code:BasicBlock, code:next_block, code:flow_contains | flow.py, receivers.py |
| `AsyncFunctionDef` | An async def function definition.<br>`AsyncFunctionDef(identifier name, arguments args, stmt* body, expr* decorator_list, expr? returns, string? type_comment, type_param* type_params)` | Same as FunctionDef | code:PyFunc, code:py_contains, code:py_calls, code:flow_contains | __init__.py, csg.py, flow.py, receivers.py |
| `AsyncWith` | async for loops and async with context managers.<br>`AsyncWith(withitem* items, stmt* body, string? type_comment)` | Same as With | code:BasicBlock, code:next_block, code:flow_contains | flow.py, receivers.py |
| `Attribute` | Attribute access, e.g.<br>`Attribute(expr value, identifier attr, expr_context ctx)` | A pyattr record per scope, base, attribute and direction (read or write, with ops); self/cls attributes resolve to class fields, others are kept by name for the boundary lift; also dotted names for call resolution | code:py_reads, code:py_writes, code:PyField, code:flow_reads, code:flow_writes | __init__.py, csg.py, receivers.py |
| `AugAssign` | Augmented assignment, such as a += 1.<br>`AugAssign(expr target, operator op, expr value)` | augment writes (x += 1), class-body define writes, cyclomatic complexity | code:py_writes | __init__.py, receivers.py |
| `BoolOp` | A boolean operation, 'or' or 'and'.<br>`BoolOp(boolop op, expr* values)` | Counted in a function's cyclomatic complexity (pyfunc.cc) |  | __init__.py, receivers.py |
| `Break` | The break and continue statements. | Control flow (flow.py): where a basic block ends and which edges leave it (pyblock, pyflow) (break edge) | code:BasicBlock, code:next_block, code:flow_contains | flow.py |
| `Call` | A function call.<br>`Call(expr func, expr* args, keyword* keywords)` | A pycall record per call (caller, line, column, callee text, resolution tier local/import/self/name, receiver and argument origins); csg.py follows the exporter's writes | code:py_calls | __init__.py, csg.py, receivers.py |
| `ClassDef` | A class definition.<br>`ClassDef(identifier name, expr* bases, keyword* keywords, stmt* body, expr* decorator_list, type_param* type_params)` | A pyclass record (id, parent, lines, bases as text and resolved base_ids); its body's own assignments become define writes, and its methods' self attributes become pyfield records | code:PyClass, code:py_contains, code:PyField, code:py_field | __init__.py, csg.py, flow.py, receivers.py |
| `Compare` | A comparison of two or more values.<br>`Compare(expr left, cmpop* ops, expr* comparators)` | Origin of a value (receivers.py): what an expression is, for the recv, fn and argument origins of pycall, pyfield and pyret: _value_, never an object of another language |  | receivers.py |
| `Constant` | A constant value.<br>`Constant(constant value, string? kind)` | The docstring test (first statement), while True loops in control flow, literal origins and PLY's reserved tokens (csg.py) |  | __init__.py, csg.py, flow.py, receivers.py |
| `Continue` | The break and continue statements. | Control flow (flow.py): where a basic block ends and which edges leave it (pyblock, pyflow) (continue edge) | code:BasicBlock, code:next_block, code:flow_contains | flow.py |
| `Del` | Variable references can be used to load the value of a variable, to assign a new value to it, or to delete it. | del writes of attributes | code:py_writes, code:flow_writes | __init__.py |
| `Dict` | A dictionary.<br>`Dict(expr* keys, expr* values)` | Origin of a value (receivers.py): what an expression is, for the recv, fn and argument origins of pycall, pyfield and pyret: _items_, a container whose elements are not followed |  | receivers.py |
| `DictComp` | List and set comprehensions, generator expressions, and dictionary comprehensions.<br>`DictComp(expr key, expr value, comprehension* generators)` | Origin of a value (receivers.py): what an expression is, for the recv, fn and argument origins of pycall, pyfield and pyret: _items_, a container whose elements are not followed |  | receivers.py |
| `ExceptHandler` | A single except clause.<br>`ExceptHandler(expr? type, identifier? name, stmt* body)` | Counted in cc; the except name's origin is unknown |  | __init__.py, receivers.py |
| `Expr` | When an expression, such as a function call, appears as a statement by itself with its return value not used or stored, it is wrapped in this container.<br>`Expr(expr value)` | Finds the docstring (a constant as the first statement), which is not a block statement |  | flow.py |
| `For` | A for loop.<br>`For(expr target, expr iter, stmt* body, stmt* orelse, string? type_comment)` | Control flow (flow.py): where a basic block ends and which edges leave it (pyblock, pyflow); counted in a function's cyclomatic complexity (pyfunc.cc); the loop variable's origin is an element of the iterable | code:BasicBlock, code:next_block, code:flow_contains | __init__.py, flow.py, receivers.py |
| `FunctionDef` | A function definition.<br>`FunctionDef(identifier name, arguments args, stmt* body, expr* decorator_list, expr? returns, string? type_comment, type_param* type_params)` | A pyfunc record (id, parent, method or not, lines, argument count, decorators, cc) and the scope of its calls, attribute reads and writes and control flow; csg.py finds PLY productions and exporter functions by it | code:PyFunc, code:py_contains, code:py_calls, code:py_reads, code:py_writes, code:flow_contains | __init__.py, csg.py, flow.py, receivers.py |
| `GeneratorExp` | List and set comprehensions, generator expressions, and dictionary comprehensions.<br>`GeneratorExp(expr elt, comprehension* generators)` | Origin of a value (receivers.py): what an expression is, for the recv, fn and argument origins of pycall, pyfield and pyret: _items_, a container whose elements are not followed |  | receivers.py |
| `Global` | global and nonlocal statements.<br>`Global(identifier* names)` | A global or nonlocal name's origin is not followed |  | receivers.py |
| `If` | An if statement.<br>`If(expr test, stmt* body, stmt* orelse)` | Control flow (flow.py): where a basic block ends and which edges leave it (pyblock, pyflow); counted in a function's cyclomatic complexity (pyfunc.cc) | code:BasicBlock, code:next_block, code:flow_contains | __init__.py, flow.py |
| `IfExp` | An expression such as a if b else c.<br>`IfExp(expr test, expr body, expr orelse)` | Counted in a function's cyclomatic complexity (pyfunc.cc); origins of both branches |  | __init__.py, receivers.py |
| `Import` | An import statement.<br>`Import(alias* names)` | An imports edge from the module, and a name in the import table that resolves calls | code:imports, code:PyExternal | __init__.py |
| `ImportFrom` | Represents from x import y.<br>`ImportFrom(identifier? module, alias* names, int? level)` | An imports edge with the names imported; relative imports resolved against the module id | code:imports, code:PyExternal | __init__.py |
| `JoinedStr` | An f-string, comprising a series of FormattedValue and Constant nodes.<br>`JoinedStr(expr* values)` | Origin of a value (receivers.py): what an expression is, for the recv, fn and argument origins of pycall, pyfield and pyret: _value_, never an object of another language |  | receivers.py |
| `Lambda` | lambda is a minimal function definition that can be used inside an expression.<br>`Lambda(arguments args, expr body)` | A scope boundary: its body is not walked as the enclosing function's |  | __init__.py, receivers.py |
| `List` | A list or tuple.<br>`List(expr* elts, expr_context ctx)` | Origin of a value (receivers.py): what an expression is, for the recv, fn and argument origins of pycall, pyfield and pyret: _items_, a container whose elements are not followed; csg.py reads reserved = (...) |  | csg.py, receivers.py |
| `ListComp` | List and set comprehensions, generator expressions, and dictionary comprehensions.<br>`ListComp(expr elt, comprehension* generators)` | Origin of a value (receivers.py): what an expression is, for the recv, fn and argument origins of pycall, pyfield and pyret: _items_, a container whose elements are not followed |  | receivers.py |
| `Match` | A match statement.<br>`Match(expr subject, match_case* cases)` | Control flow (flow.py): where a basic block ends and which edges leave it (pyblock, pyflow) (case and nomatch edges) | code:BasicBlock, code:next_block, code:flow_contains | flow.py |
| `MatchAs` | A match "as-pattern", capture pattern or wildcard pattern.<br>`MatchAs(pattern? pattern, identifier? name)` | A bare case _: makes a match exhaustive (no nomatch edge) | code:BasicBlock, code:next_block, code:flow_contains | flow.py |
| `Module` | A Python module, as with file input.<br>`Module(stmt* body, type_ignore* type_ignores)` | The tree of a file: a pymod record (id from the path, line count, first 200 characters of the docstring); csg.py parses FreeCAD's grammar and exporter files | code:PyModule, code:py_declared_in | __init__.py, csg.py |
| `Name` | A variable name.<br>`Name(identifier id, expr_context ctx)` | Plain names: call targets, import heads, self/cls, assignment targets; csg.py looks for reserved |  | __init__.py, csg.py, flow.py, receivers.py |
| `NamedExpr` | A named expression.<br>`NamedExpr(expr target, expr value)` | Origin of a value (receivers.py): what an expression is, for the recv, fn and argument origins of pycall, pyfield and pyret: a walrus assignment gives its name an origin |  | receivers.py |
| `Nonlocal` | global and nonlocal statements.<br>`Nonlocal(identifier* names)` | Same as Global |  | receivers.py |
| `Raise` | A raise statement.<br>`Raise(expr? exc, expr? cause)` | Control flow (flow.py): where a basic block ends and which edges leave it (pyblock, pyflow) (raise edge) | code:BasicBlock, code:next_block, code:flow_contains | flow.py |
| `Return` | A return statement.<br>`Return(expr? value)` | Control flow (flow.py): where a basic block ends and which edges leave it (pyblock, pyflow) (return and guard edges); a function's returned origins (pyret) | code:BasicBlock, code:next_block, code:flow_contains | flow.py, receivers.py |
| `Set` | A set.<br>`Set(expr* elts)` | Origin of a value (receivers.py): what an expression is, for the recv, fn and argument origins of pycall, pyfield and pyret: _items_, a container whose elements are not followed |  | receivers.py |
| `SetComp` | List and set comprehensions, generator expressions, and dictionary comprehensions.<br>`SetComp(expr elt, comprehension* generators)` | Origin of a value (receivers.py): what an expression is, for the recv, fn and argument origins of pycall, pyfield and pyret: _items_, a container whose elements are not followed |  | receivers.py |
| `Slice` | Regular slicing (on the form lower:upper or lower:upper:step).<br>`Slice(expr? lower, expr? upper, expr? step)` | x[a:b] keeps the origin of x as a whole (an element otherwise) |  | receivers.py |
| `Starred` | A *var variable reference.<br>`Starred(expr value, expr_context ctx)` | Unpacking: an argument or target whose origin cannot be followed |  | receivers.py |
| `Store` | Variable references can be used to load the value of a variable, to assign a new value to it, or to delete it. | Tells an attribute write from a read (assign, augment, item) | code:py_writes, code:flow_writes | __init__.py |
| `Subscript` | A subscript, such as l[1].<br>`Subscript(expr value, expr slice, expr_context ctx)` | item writes (self.x[k] = v), element origins (x[0]); csg.py reads p[3]['h'] keyword reads of productions | code:py_writes | __init__.py, csg.py, receivers.py |
| `Try` | try blocks.<br>`Try(stmt* body, excepthandler* handlers, stmt* orelse, stmt* finalbody)` | Control flow (flow.py): where a basic block ends and which edges leave it (pyblock, pyflow); counted in a function's cyclomatic complexity (pyfunc.cc) | code:BasicBlock, code:next_block, code:flow_contains | __init__.py, flow.py |
| `TryStar` | try blocks which are followed by except* clauses.<br>`TryStar(stmt* body, excepthandler* handlers, stmt* orelse, stmt* finalbody)` | Control flow (flow.py): where a basic block ends and which edges leave it (pyblock, pyflow) | code:BasicBlock, code:next_block, code:flow_contains | flow.py |
| `Tuple` | A list or tuple.<br>`Tuple(expr* elts, expr_context ctx)` | Origin of a value (receivers.py): what an expression is, for the recv, fn and argument origins of pycall, pyfield and pyret: _items_, a container whose elements are not followed; csg.py reads reserved = (...) |  | csg.py, receivers.py |
| `While` | A while loop.<br>`While(expr test, stmt* body, stmt* orelse)` | Control flow (flow.py): where a basic block ends and which edges leave it (pyblock, pyflow); counted in a function's cyclomatic complexity (pyfunc.cc) | code:BasicBlock, code:next_block, code:flow_contains | __init__.py, flow.py |
| `With` | A with block.<br>`With(withitem* items, stmt* body, string? type_comment)` | Control flow (flow.py): where a basic block ends and which edges leave it (pyblock, pyflow); counted in a function's cyclomatic complexity (pyfunc.cc); a with target makes its name's origin unknown | code:BasicBlock, code:next_block, code:flow_contains | __init__.py, flow.py, receivers.py |
| `Yield` | A yield or yield from expression.<br>`Yield(expr? value)` | A generator's returned values are not followed (pyret) |  | receivers.py |
| `YieldFrom` | A yield or yield from expression.<br>`YieldFrom(expr value)` | Same as Yield |  | receivers.py |
| `comprehension` | One for clause in a comprehension.<br>`comprehension(expr target, expr iter, expr* ifs, int is_async)` | Counted in a function's cyclomatic complexity (pyfunc.cc); its target's origin is an element of the iterable |  | __init__.py, receivers.py |
| `expr` | Abstract: the base of every expr node; never produced itself. | Type annotations, and isinstance tests for expression nodes |  | __init__.py, receivers.py |
| `stmt` | Abstract: the base of every stmt node; never produced itself. | Type annotation of the flow builder's statement functions |  | flow.py |

### Offered, not consumed (75)

| Element | Category | Meaning |
|---|---|---|
| `Add` | operator | Binary operator tokens. |
| `And` | boolop | Boolean operator tokens. |
| `Assert` | stmt | An assertion.<br>`Assert(expr test, expr? msg)` |
| `AugLoad` | deprecated | Deprecated; the parser no longer produces it (kept so that old code imports). |
| `AugStore` | deprecated | Deprecated; the parser no longer produces it (kept so that old code imports). |
| `Await` | expr | An await expression.<br>`Await(expr value)` |
| `BinOp` | expr | A binary operation (like addition or division).<br>`BinOp(expr left, operator op, expr right)` |
| `BitAnd` | operator | Binary operator tokens. |
| `BitOr` | operator | Binary operator tokens. |
| `BitXor` | operator | Binary operator tokens. |
| `Delete` | stmt | Represents a del statement.<br>`Delete(expr* targets)` |
| `Div` | operator | Binary operator tokens. |
| `Eq` | cmpop | Comparison operator tokens. |
| `Expression` | mod | A single Python expression input.<br>`Expression(expr body)` |
| `ExtSlice` | deprecated | Deprecated; the parser no longer produces it (kept so that old code imports). |
| `FloorDiv` | operator | Binary operator tokens. |
| `FormattedValue` | expr | Node representing a single formatting field in an f-string.<br>`FormattedValue(expr value, int conversion, expr? format_spec)` |
| `FunctionType` | mod | A representation of an old-style type comments for functions, as Python versions prior to 3.5 didn't support PEP 484 annotations.<br>`FunctionType(expr* argtypes, expr returns)` |
| `Gt` | cmpop | Comparison operator tokens. |
| `GtE` | cmpop | Comparison operator tokens. |
| `In` | cmpop | Comparison operator tokens. |
| `Index` | deprecated | Deprecated; the parser no longer produces it (kept so that old code imports). |
| `Interactive` | mod | A single interactive input, like in tut-interac.<br>`Interactive(stmt* body)` |
| `Invert` | unaryop | Unary operator tokens. |
| `Is` | cmpop | Comparison operator tokens. |
| `IsNot` | cmpop | Comparison operator tokens. |
| `LShift` | operator | Binary operator tokens. |
| `Load` | expr_context | Variable references can be used to load the value of a variable, to assign a new value to it, or to delete it. |
| `Lt` | cmpop | Comparison operator tokens. |
| `LtE` | cmpop | Comparison operator tokens. |
| `MatMult` | operator | Binary operator tokens. |
| `MatchClass` | pattern | A match class pattern.<br>`MatchClass(expr cls, pattern* patterns, identifier* kwd_attrs, pattern* kwd_patterns)` |
| `MatchMapping` | pattern | A match mapping pattern.<br>`MatchMapping(expr* keys, pattern* patterns, identifier? rest)` |
| `MatchOr` | pattern | A match "or-pattern".<br>`MatchOr(pattern* patterns)` |
| `MatchSequence` | pattern | A match sequence pattern.<br>`MatchSequence(pattern* patterns)` |
| `MatchSingleton` | pattern | A match literal pattern that compares by identity.<br>`MatchSingleton(constant value)` |
| `MatchStar` | pattern | Matches the rest of the sequence in a variable length match sequence pattern.<br>`MatchStar(identifier? name)` |
| `MatchValue` | pattern | A match literal or value pattern that compares by equality.<br>`MatchValue(expr value)` |
| `Mod` | operator | Binary operator tokens. |
| `Mult` | operator | Binary operator tokens. |
| `Not` | unaryop | Unary operator tokens. |
| `NotEq` | cmpop | Comparison operator tokens. |
| `NotIn` | cmpop | Comparison operator tokens. |
| `Or` | boolop | Boolean operator tokens. |
| `Param` | deprecated | Deprecated; the parser no longer produces it (kept so that old code imports). |
| `ParamSpec` | type_param | A typing.ParamSpec.<br>`ParamSpec(identifier name, expr? default_value)` |
| `Pass` | stmt | A pass statement. |
| `Pow` | operator | Binary operator tokens. |
| `RShift` | operator | Binary operator tokens. |
| `Sub` | operator | Binary operator tokens. |
| `Suite` | deprecated | Deprecated; the parser no longer produces it (kept so that old code imports). |
| `TypeAlias` | stmt | A type alias created through the type statement.<br>`TypeAlias(expr name, type_param* type_params, expr value)` |
| `TypeIgnore` | type_ignore | A # type:<br>`TypeIgnore(int lineno, string tag)` |
| `TypeVar` | type_param | A typing.TypeVar.<br>`TypeVar(identifier name, expr? bound, expr? default_value)` |
| `TypeVarTuple` | type_param | A typing.TypeVarTuple.<br>`TypeVarTuple(identifier name, expr? default_value)` |
| `UAdd` | unaryop | Unary operator tokens. |
| `USub` | unaryop | Unary operator tokens. |
| `UnaryOp` | expr | A unary operation.<br>`UnaryOp(unaryop op, expr operand)` |
| `alias` | node | Both parameters are raw strings of the names.<br>`alias(identifier name, identifier? asname)` |
| `arg` | node | A single argument in a list.<br>`arg(identifier arg, expr? annotation, string? type_comment)` |
| `arguments` | node | The arguments for a function.<br>`arguments(arg* posonlyargs, arg* args, arg? vararg, arg* kwonlyargs, expr* kw_defaults, arg? kwarg, expr* defaults)` |
| `boolop` | abstract | Abstract: the base of every boolop node; never produced itself. |
| `cmpop` | abstract | Abstract: the base of every cmpop node; never produced itself. |
| `excepthandler` | abstract | Abstract: the base of every excepthandler node; never produced itself. |
| `expr_context` | abstract | Abstract: the base of every expr_context node; never produced itself. |
| `keyword` | node | A keyword argument to a function call or class definition.<br>`keyword(identifier? arg, expr value)` |
| `match_case` | node | A single case pattern in a match statement.<br>`match_case(pattern pattern, expr? guard, stmt* body)` |
| `mod` | abstract | Abstract: the base of every mod node; never produced itself. |
| `operator` | abstract | Abstract: the base of every operator node; never produced itself. |
| `pattern` | abstract | Abstract: the base of every pattern node; never produced itself. |
| `slice` | deprecated | Deprecated; the parser no longer produces it (kept so that old code imports). |
| `type_ignore` | abstract | Abstract: the base of every type_ignore node; never produced itself. |
| `type_param` | abstract | Abstract: the base of every type_param node; never produced itself. |
| `unaryop` | abstract | Abstract: the base of every unaryop node; never produced itself. |
| `withitem` | node | A single context manager in a with block.<br>`withitem(expr context_expr, expr? optional_vars)` |

<a id="node-attributes"></a>

## Location and other attributes of every node

Attributes every node class has besides its fields. Locations are on statements, expressions and a few others (arguments, keywords, patterns, except handlers).

Offered by: class ast.AST

### Consumed (3)

| Element | Meaning | Used for | Feeds | In |
|---|---|---|---|---|
| `lineno` | Instances of expr and stmt subclasses have lineno, col_offset, end_lineno, and end_col_offset attributes. | Line of every record (pymod length, pyclass, pyfunc, pycall, pyattr lines) and of each block |  | __init__.py, csg.py, flow.py |
| `col_offset` | Instances of expr and stmt subclasses have lineno, col_offset, end_lineno, and end_col_offset attributes. | Column of a pycall (UTF-8 byte offset, as the parser counts) |  | __init__.py, csg.py |
| `end_lineno` | Instances of expr and stmt subclasses have lineno, col_offset, end_lineno, and end_col_offset attributes. | End line of classes, functions and blocks |  | __init__.py, csg.py, flow.py |

### Offered, not consumed (4)

| Element | Meaning |
|---|---|
| `end_col_offset` | Instances of expr and stmt subclasses have lineno, col_offset, end_lineno, and end_col_offset attributes. *Not recorded: a call's span would need it.* |
| `type_comment` | type_comment is an optional string with the type annotation as a comment. *Always None: type_comments is not set (python-ast.config.md).* |
| `_fields` | Each concrete class has an attribute _fields which gives the names of all child nodes. |
| `_field_types` | The _field_types attribute on each concrete class is a dictionary mapping field names (as also listed in _fields) to their types. |

<a id="helpers"></a>

## Helper functions and classes

Functions and classes of the module for parsing, walking and printing trees.

Offered by: module ast (Lib/ast.py)

### Consumed (5)

| Element | Meaning | Used for | Feeds | In |
|---|---|---|---|---|
| `get_docstring` | Return the docstring of the given node (which must be a FunctionDef, AsyncFunctionDef, ClassDef, or Module node), or None if it has no docstring. | pymod.doc; csg.py reads PLY productions' grammar from their docstrings |  | __init__.py, csg.py |
| `iter_child_nodes` | Yield all direct child nodes of node, that is, all fields that are nodes and all items of fields that are lists of nodes. | Scoped walks that stop at nested functions and classes |  | __init__.py, receivers.py |
| `parse` | Parse the source into an AST node. | One call per file |  | __init__.py, csg.py |
| `unparse` | Unparse an AST object and generate a string with code that would produce an equivalent AST object if parsed back with parse. | Source text of callees, bases, decorators and attribute bases (cut at 120 characters) |  | __init__.py |
| `walk` | Recursively yield all descendant nodes in the tree starting at node (including node itself), in no specified order. | Whole-tree walks: the import table, cyclomatic complexity, class-body defines |  | __init__.py, csg.py, flow.py |

### Offered, not consumed (9)

| Element | Meaning |
|---|---|
| `NodeTransformer` | A NodeVisitor subclass that walks the abstract syntax tree and allows modification of nodes. |
| `NodeVisitor` | A node visitor base class that walks the abstract syntax tree and calls a visitor function for every node found. *Walks are written by hand with explicit stacks (no recursion limit).* |
| `copy_location` | Copy source location (AST.lineno, AST.col_offset, AST.end_lineno, and AST.end_col_offset) from old_node to new_node if possible, and return new_node. |
| `dump` | Return a formatted dump of the tree in node. |
| `fix_missing_locations` | When you compile a node tree with compile, the compiler expects AST.lineno and AST.col_offset attributes for every node that supports them. |
| `get_source_segment` | Get source code segment of the source that generated node. *unparse is used instead, so recorded text is normalised, not the source as written.* |
| `increment_lineno` | Increment the line number and end line number of each node in the tree starting at node by n. |
| `iter_fields` | Yield a tuple of (fieldname, value) for each field in node._fields that is present on node. |
| `literal_eval` | Evaluate an expression node or a string containing only a Python literal or container display. |
