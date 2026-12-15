# libclang output - what it gives back and what codegraph uses

<!-- Generated from libclang.output.yaml by `uv run cg-scan-sources render`. Do not edit. -->

**Version described:** libclang 21.1.8 (Ubuntu libclang-21.so.1); Python bindings clang==21.1.7  
**Checked against:** codegraph@e4f0b2b, 2026-12-15  
**Run by:** `cg-extract-cpp`  
**Upstream:** [clang-c/Index.h at llvmorg-21.1.8](https://github.com/llvm/llvm-project/blob/llvmorg-21.1.8/clang/include/clang-c/Index.h); [Python bindings clang/cindex.py at llvmorg-21.1.7](https://github.com/llvm/llvm-project/blob/llvmorg-21.1.7/clang/bindings/python/clang/cindex.py); [libclang C interface reference](https://clang.llvm.org/doxygen/group__CINDEX.html)

A parsed translation unit is a tree of cursors. Each cursor has a kind (declaration, reference, expression, statement, attribute, preprocessing), a location and extent, and links to the declaration it refers to; types, tokens, diagnostics and the include list hang off the cursors and the translation unit. This page lists everything the bindings offer at this version, with the upstream's own one-line meaning, and splits it into what cg-extract-cpp consumes (and which fact schema elements that feeds) and what it leaves unread. "Consumed" is found by looking for the element's name in the extractor's code, so for methods it is by name only: `.spelling` counts for every class that has one.

Set up or read in: `packages/extract-cpp/src/codegraph_extract_cpp/extract.py`, `packages/extract-cpp/src/codegraph_extract_cpp/flow.py`, `packages/extract-cpp/src/codegraph_extract_cpp/toolchain.py`

| Group | Offered | Consumed |
|---|---|---|
| [Cursor kinds](#cursor-kinds) | 273 | 64 |
| [Type kinds](#type-kinds) | 113 | 1 |
| [Translation unit](#tu-api) | 12 | 2 |
| [Cursor properties and methods](#cursor-api) | 67 | 22 |
| [Type properties and methods](#type-api) | 33 | 3 |
| [Diagnostics](#diagnostic-api) | 16 | 4 |
| [Source locations](#location-api) | 5 | 4 |
| [Source ranges (extents)](#range-api) | 2 | 2 |
| [Tokens](#token-api) | 5 | 1 |
| [Inclusions (TranslationUnit.get_includes)](#inclusion-api) | 1 | 0 |
| [Files](#file-api) | 2 | 1 |
| [C API outside the bindings](#c-api) | 9 | 3 |

<a id="cursor-kinds"></a>

## Cursor kinds

What a node of the tree is. The extractor walks only cursors located in project files (the profile's project_dirs and the build dir, minus exclude).

Offered by: enum CXCursorKind (Index.h); clang.cindex.CursorKind

### Consumed (64)

| Element | Meaning | Used for | Feeds | In |
|---|---|---|---|---|
| `UNEXPOSED_DECL` (1) | A declaration whose specific kind is not exposed via this interface. | Returned for a cursor kind newer than the bindings, so that the walk goes on. |  | extract.py |
| `STRUCT_DECL` (2) | A C or C++ struct. | A sym record; the scope for its members and base specifiers. | code:Class, code:contains_sym, code:declared_in | extract.py |
| `UNION_DECL` (3) | A C or C++ union. | A sym record; the scope for its members and base specifiers. | code:Class, code:contains_sym, code:declared_in | extract.py |
| `CLASS_DECL` (4) | A C++ class. | A sym record; the scope for its members and base specifiers. | code:Class, code:contains_sym, code:declared_in | extract.py |
| `ENUM_DECL` (5) | An enumeration. | A sym record. | code:Enum | extract.py |
| `FIELD_DECL` (6) | A field (in C) or non-static data member (in C++) in a struct, union, or C++ class. | A sym record; the target of field writes and reads. | code:Field | extract.py |
| `ENUM_CONSTANT_DECL` (7) | An enumerator constant. | An enum constant as an argument or initialiser value ({"enum"} in callarg / init records). |  | extract.py |
| `FUNCTION_DECL` (8) | A function. | A sym record for each declaration and definition; a definition also gets a metric record (lines, cc) and, under the profile's flow paths, its control flow. | code:Function, code:contains_sym, code:declared_in | extract.py |
| `VAR_DECL` (9) | A variable. | A sym record for a variable at namespace or class scope (locals are skipped); a brace initialiser holding strings or functions gives an init record. | code:Variable | extract.py |
| `PARM_DECL` (10) | A function or method parameter. | In control flow: parameters are skipped when finding the body, and a test of a parameter marks a guard. |  | flow.py |
| `TYPEDEF_DECL` (20) | A typedef. | A sym record. | code:Type | extract.py |
| `CXX_METHOD` (21) | A C++ class method. | A sym record for each declaration and definition; a definition also gets a metric record (lines, cc) and, under the profile's flow paths, its control flow. | code:Function, code:contains_sym, code:declared_in | extract.py |
| `NAMESPACE` (22) | A C++ namespace. | A sym record; a scope for qualified names. | code:Namespace, code:contains_sym | extract.py |
| `CONSTRUCTOR` (24) | A C++ constructor. | A sym record for each declaration and definition; a definition also gets a metric record (lines, cc) and, under the profile's flow paths, its control flow. | code:Function, code:contains_sym, code:declared_in | extract.py, flow.py |
| `DESTRUCTOR` (25) | A C++ destructor. | A sym record for each declaration and definition; a definition also gets a metric record (lines, cc) and, under the profile's flow paths, its control flow. | code:Function, code:contains_sym, code:declared_in | extract.py |
| `CONVERSION_FUNCTION` (26) | A C++ conversion function. | A sym record for each declaration and definition; a definition also gets a metric record (lines, cc) and, under the profile's flow paths, its control flow. | code:Function, code:contains_sym, code:declared_in | extract.py |
| `FUNCTION_TEMPLATE` (30) | A C++ function template. | A sym record for each declaration and definition; a definition also gets a metric record (lines, cc) and, under the profile's flow paths, its control flow. | code:Function, code:contains_sym, code:declared_in | extract.py, flow.py |
| `CLASS_TEMPLATE` (31) | A C++ class template. | A sym record; the scope for its members and base specifiers. | code:Class, code:contains_sym, code:declared_in | extract.py |
| `CLASS_TEMPLATE_PARTIAL_SPECIALIZATION` (32) | A C++ class template partial specialization. | A sym record; the scope for its members and base specifiers. | code:Class, code:contains_sym, code:declared_in | extract.py |
| `TYPE_ALIAS_DECL` (36) | A C++ alias declaration | A sym record. | code:Type | extract.py |
| `TYPE_REF` (43) | A reference to a type declaration. | A type named in a function's signature or body. | code:uses_type | extract.py, flow.py |
| `CXX_BASE_SPECIFIER` (44) |  | Base class of the class being walked, with its access. | code:inherits | extract.py |
| `TEMPLATE_REF` (45) | A reference to a class template, function template, template template parameter, or class template partial specialization. | Recognised as names that are not values (qualifiers before a name). |  | extract.py, flow.py |
| `NAMESPACE_REF` (46) | A reference to a namespace or namespace alias. | Recognised as names that are not values (qualifiers before a name). |  | extract.py, flow.py |
| `MEMBER_REF` (47) | A reference to a member of a struct, union, or class that occurs in some non-expression context, e.g., a designated initializer. | A field named in a constructor's initializer list (a write, op init) or a designated initialiser. | code:writes, code:cpp_flow_writes | extract.py, flow.py |
| `UNEXPOSED_EXPR` (100) | An expression whose specific kind is not exposed via this interface. | Looked through to reach the value of an argument or initialiser, or the target of a write. |  | extract.py, flow.py |
| `DECL_REF_EXPR` (101) | An expression that refers to some value declaration, such as a function, variable, or enumerator. | A name used in an expression: a function named without being called, or a variable read or written. | code:references, code:reads, code:writes, code:cpp_flow_reads, code:cpp_flow_writes | extract.py, flow.py |
| `MEMBER_REF_EXPR` (102) | An expression that refers to a member of a struct, union, class, Objective-C class, etc. | A field used in an expression: read or written. | code:reads, code:writes, code:cpp_flow_reads, code:cpp_flow_writes | extract.py |
| `CALL_EXPR` (103) | An expression that calls a function. | A call of the referenced function: the calls edge with its sites; callarg records; INTO from the call site in control flow. | code:calls, code:into | extract.py |
| `INTEGER_LITERAL` (106) | An integer literal. | In control flow: a comparison with 0 or null marks a guard (every_valid_path). |  | flow.py |
| `STRING_LITERAL` (109) | A string literal. | A string as an argument, initialiser or return value (callarg, init, ret records; read by cg-lift-boundaries). |  | extract.py |
| `PAREN_EXPR` (111) | A parenthesized expression, e.g. | Looked through to reach the value of an argument or initialiser, or the target of a write. |  | extract.py, flow.py |
| `UNARY_OPERATOR` (112) | This represents the unary-expression's (except sizeof and alignof). | Looked through to reach the value of an argument or initialiser, or the target of a write. |  | extract.py |
| `ARRAY_SUBSCRIPT_EXPR` (113) | [C99 6.5.2.1] Array Subscripting. | Tells a write from a read (ops assign, compound, item). | code:writes, code:cpp_flow_writes | extract.py |
| `BINARY_OPERATOR` (114) | A builtin binary operation expression such as "x + y" or "x <= y". | Tells a write from a read (ops assign, compound, item). | code:writes, code:cpp_flow_writes | extract.py |
| `COMPOUND_ASSIGNMENT_OPERATOR` (115) | Compound assignment such as "+=". | Tells a write from a read (ops assign, compound, item). | code:writes, code:cpp_flow_writes | extract.py |
| `CONDITIONAL_OPERATOR` (116) | The ?: | Control flow: where basic blocks start and end and how they join (flow.py). Branches also count towards cc. | code:BasicBlock, code:cpp_flow_contains, code:next_block | extract.py |
| `CSTYLE_CAST_EXPR` (117) | An explicit cast in C (C99 6.5.4) or a C-style cast in C++ (C++ [expr.cast]), which uses the syntax (Type)expr. | Looked through to reach the value of an argument or initialiser, or the target of a write. |  | extract.py, flow.py |
| `INIT_LIST_EXPR` (119) | Describes an C or C++ initializer list. | A brace initialiser: rows of an init record (PyMethodDef and similar tables). |  | extract.py |
| `GNU_NULL_EXPR` (123) | Implements the GNU __null extension, which is a name for a null pointer constant that has integral type (e.g., int or long) and is the same size and alignment as a pointer. | In control flow: a comparison with 0 or null marks a guard (every_valid_path). |  | flow.py |
| `CXX_STATIC_CAST_EXPR` (124) | C++'s static_cast<> expression. | Looked through to reach the value of an argument or initialiser, or the target of a write. |  | extract.py, flow.py |
| `CXX_REINTERPRET_CAST_EXPR` (126) | C++'s reinterpret_cast<> expression. | Looked through to reach the value of an argument or initialiser, or the target of a write. |  | extract.py |
| `CXX_CONST_CAST_EXPR` (127) | C++'s const_cast<> expression. | Looked through to reach the value of an argument or initialiser, or the target of a write. |  | extract.py |
| `CXX_FUNCTIONAL_CAST_EXPR` (128) | Represents an explicit C++ type conversion that uses "functional" notion (C++ [expr.type.conv]). | Looked through to reach the value of an argument or initialiser, or the target of a write. |  | extract.py |
| `CXX_NULL_PTR_LITERAL_EXPR` (131) | [C++0x 2.14.7] C++ Pointer Literal. | In control flow: a comparison with 0 or null marks a guard (every_valid_path). |  | flow.py |
| `CXX_THROW_EXPR` (133) | [C++ 15] C++ Throw Expression. | Control flow: where basic blocks start and end and how they join (flow.py). Branches also count towards cc. | code:BasicBlock, code:cpp_flow_contains, code:next_block | flow.py |
| `LABEL_STMT` (201) | A labelled statement in a function. | Control flow: where basic blocks start and end and how they join (flow.py). Branches also count towards cc. | code:BasicBlock, code:cpp_flow_contains, code:next_block | flow.py |
| `COMPOUND_STMT` (202) | A group of statements like { stmt stmt }. | Control flow: where basic blocks start and end and how they join (flow.py). Branches also count towards cc. | code:BasicBlock, code:cpp_flow_contains, code:next_block | flow.py |
| `CASE_STMT` (203) | A case statement. | Control flow: where basic blocks start and end and how they join (flow.py). Branches also count towards cc. | code:BasicBlock, code:cpp_flow_contains, code:next_block | extract.py, flow.py |
| `DEFAULT_STMT` (204) | A default statement. | Control flow: where basic blocks start and end and how they join (flow.py). Branches also count towards cc. | code:BasicBlock, code:cpp_flow_contains, code:next_block | flow.py |
| `IF_STMT` (205) | An if statement | Control flow: where basic blocks start and end and how they join (flow.py). Branches also count towards cc. | code:BasicBlock, code:cpp_flow_contains, code:next_block | extract.py, flow.py |
| `SWITCH_STMT` (206) | A switch statement. | Control flow: where basic blocks start and end and how they join (flow.py). Branches also count towards cc. | code:BasicBlock, code:cpp_flow_contains, code:next_block | flow.py |
| `WHILE_STMT` (207) | A while statement. | Control flow: where basic blocks start and end and how they join (flow.py). Branches also count towards cc. | code:BasicBlock, code:cpp_flow_contains, code:next_block | extract.py, flow.py |
| `DO_STMT` (208) | A do statement. | Control flow: where basic blocks start and end and how they join (flow.py). Branches also count towards cc. | code:BasicBlock, code:cpp_flow_contains, code:next_block | extract.py, flow.py |
| `FOR_STMT` (209) | A for statement. | Control flow: where basic blocks start and end and how they join (flow.py). Branches also count towards cc. | code:BasicBlock, code:cpp_flow_contains, code:next_block | extract.py, flow.py |
| `GOTO_STMT` (210) | A goto statement. | Control flow: where basic blocks start and end and how they join (flow.py). Branches also count towards cc. | code:BasicBlock, code:cpp_flow_contains, code:next_block | flow.py |
| `CONTINUE_STMT` (212) | A continue statement. | Control flow: where basic blocks start and end and how they join (flow.py). Branches also count towards cc. | code:BasicBlock, code:cpp_flow_contains, code:next_block | flow.py |
| `BREAK_STMT` (213) | A break statement. | Control flow: where basic blocks start and end and how they join (flow.py). Branches also count towards cc. | code:BasicBlock, code:cpp_flow_contains, code:next_block | flow.py |
| `RETURN_STMT` (214) | A return statement. | Control flow: where basic blocks start and end and how they join (flow.py). Branches also count towards cc. | code:BasicBlock, code:cpp_flow_contains, code:next_block | extract.py, flow.py |
| `CXX_CATCH_STMT` (223) | C++'s catch statement. | Control flow: where basic blocks start and end and how they join (flow.py). Branches also count towards cc. | code:BasicBlock, code:cpp_flow_contains, code:next_block | extract.py, flow.py |
| `CXX_TRY_STMT` (224) | C++'s try statement. | Control flow: where basic blocks start and end and how they join (flow.py). Branches also count towards cc. | code:BasicBlock, code:cpp_flow_contains, code:next_block | flow.py |
| `CXX_FOR_RANGE_STMT` (225) | C++'s for (* : | Control flow: where basic blocks start and end and how they join (flow.py). Branches also count towards cc. | code:BasicBlock, code:cpp_flow_contains, code:next_block | extract.py, flow.py |
| `TRANSLATION_UNIT` (350) | Cursor that represents the translation unit itself. | The root; where the walk starts and where qualified names end. |  | extract.py |
| `INCLUSION_DIRECTIVE` (503) |  | Every #include line, with its line, also for headers already included. Needs the detailed preprocessing record. | code:includes | extract.py |

### Offered, not consumed (209)

| Element | Category | Meaning |
|---|---|---|
| `OBJC_INTERFACE_DECL` (11) | declaration | An Objective-C \@interface. |
| `OBJC_CATEGORY_DECL` (12) | declaration | An Objective-C \@interface for a category. |
| `OBJC_PROTOCOL_DECL` (13) | declaration | An Objective-C \@protocol declaration. |
| `OBJC_PROPERTY_DECL` (14) | declaration | An Objective-C \@property declaration. |
| `OBJC_IVAR_DECL` (15) | declaration | An Objective-C instance variable. |
| `OBJC_INSTANCE_METHOD_DECL` (16) | declaration | An Objective-C instance method. |
| `OBJC_CLASS_METHOD_DECL` (17) | declaration | An Objective-C class method. |
| `OBJC_IMPLEMENTATION_DECL` (18) | declaration | An Objective-C \@implementation. |
| `OBJC_CATEGORY_IMPL_DECL` (19) | declaration | An Objective-C \@implementation for a category. |
| `LINKAGE_SPEC` (23) | declaration | A linkage specification, e.g. |
| `TEMPLATE_TYPE_PARAMETER` (27) | declaration | A C++ template type parameter. |
| `TEMPLATE_NON_TYPE_PARAMETER` (28) | declaration | A C++ non-type template parameter. |
| `TEMPLATE_TEMPLATE_PARAMETER` (29) | declaration | A C++ template template parameter. |
| `NAMESPACE_ALIAS` (33) | declaration | A C++ namespace alias declaration. |
| `USING_DIRECTIVE` (34) | declaration | A C++ using directive. |
| `USING_DECLARATION` (35) | declaration | A C++ using declaration. |
| `OBJC_SYNTHESIZE_DECL` (37) | declaration | An Objective-C \@synthesize definition. |
| `OBJC_DYNAMIC_DECL` (38) | declaration | An Objective-C \@dynamic definition. |
| `CXX_ACCESS_SPEC_DECL` (39) | declaration | An access specifier. |
| `OBJC_SUPER_CLASS_REF` (40) | reference |  |
| `OBJC_PROTOCOL_REF` (41) | reference |  |
| `OBJC_CLASS_REF` (42) | reference |  |
| `LABEL_REF` (48) | reference | A reference to a labeled statement. |
| `OVERLOADED_DECL_REF` (49) | reference | A reference to a set of overloaded functions or function templates that has not yet been resolved to a specific function or function template. |
| `VARIABLE_REF` (50) | reference | A reference to a variable that occurs in some non-expression context, e.g., a C++ lambda capture list. |
| `INVALID_FILE` (70) | invalid |  |
| `NO_DECL_FOUND` (71) | invalid |  |
| `NOT_IMPLEMENTED` (72) | invalid |  |
| `INVALID_CODE` (73) | invalid |  |
| `OBJC_MESSAGE_EXPR` (104) | expression | An expression that sends a message to an Objective-C object or class. |
| `BLOCK_EXPR` (105) | expression | An expression that represents a block literal. |
| `FLOATING_LITERAL` (107) | expression | A floating point number literal. |
| `IMAGINARY_LITERAL` (108) | expression | An imaginary number literal. |
| `CHARACTER_LITERAL` (110) | expression | A character literal. |
| `COMPOUND_LITERAL_EXPR` (118) | expression | [C99 6.5.2.5] |
| `ADDR_LABEL_EXPR` (120) | expression | The GNU address of label extension, representing &&label. |
| `StmtExpr` (121) | expression | This is the GNU Statement Expression extension: |
| `GENERIC_SELECTION_EXPR` (122) | expression | Represents a C11 generic selection. |
| `CXX_DYNAMIC_CAST_EXPR` (125) | expression | C++'s dynamic_cast<> expression. |
| `CXX_TYPEID_EXPR` (129) | expression | A C++ typeid expression (C++ [expr.typeid]). |
| `CXX_BOOL_LITERAL_EXPR` (130) | expression | [C++ 2.13.5] C++ Boolean Literal. |
| `CXX_THIS_EXPR` (132) | expression | Represents the "this" expression in C++ |
| `CXX_NEW_EXPR` (134) | expression | A new expression for memory allocation and constructor calls, e.g: |
| `CXX_DELETE_EXPR` (135) | expression | A delete expression for memory deallocation and destructor calls, e.g. |
| `CXX_UNARY_EXPR` (136) | expression | A unary expression. |
| `OBJC_STRING_LITERAL` (137) | expression | An Objective-C string literal i.e. |
| `OBJC_ENCODE_EXPR` (138) | expression | An Objective-C \@encode expression. |
| `OBJC_SELECTOR_EXPR` (139) | expression | An Objective-C \@selector expression. |
| `OBJC_PROTOCOL_EXPR` (140) | expression | An Objective-C \@protocol expression. |
| `OBJC_BRIDGE_CAST_EXPR` (141) | expression | An Objective-C "bridged" cast expression, which casts between Objective-C pointers and C pointers, transferring ownership in the process. |
| `PACK_EXPANSION_EXPR` (142) | expression | Represents a C++0x pack expansion that produces a sequence of expressions. |
| `SIZE_OF_PACK_EXPR` (143) | expression | Represents an expression that computes the length of a parameter pack. |
| `LAMBDA_EXPR` (144) | expression |  |
| `OBJ_BOOL_LITERAL_EXPR` (145) | expression | Objective-c Boolean Literal. |
| `OBJ_SELF_EXPR` (146) | expression | Represents the "self" expression in an Objective-C method. |
| `OMP_ARRAY_SECTION_EXPR` (147) | expression | OpenMP 5.0 [2.1.5, Array Section]. |
| `OBJC_AVAILABILITY_CHECK_EXPR` (148) | expression | Represents an @available(...) check. |
| `FIXED_POINT_LITERAL` (149) | expression | Fixed point literal |
| `OMP_ARRAY_SHAPING_EXPR` (150) | expression | OpenMP 5.0 [2.1.4, Array Shaping]. |
| `OMP_ITERATOR_EXPR` (151) | expression | OpenMP 5.0 [2.1.6 Iterators] |
| `CXX_ADDRSPACE_CAST_EXPR` (152) | expression | OpenCL's addrspace_cast<> expression. |
| `CONCEPT_SPECIALIZATION_EXPR` (153) | expression | Expression that references a C++20 concept. |
| `REQUIRES_EXPR` (154) | expression | Expression that references a C++20 requires expression. |
| `CXX_PAREN_LIST_INIT_EXPR` (155) | expression | Expression that references a C++20 parenthesized list aggregate initializer. |
| `PACK_INDEXING_EXPR` (156) | expression | Represents a C++26 pack indexing expression. |
| `UNEXPOSED_STMT` (200) | statement | A statement whose specific kind is not exposed via this interface. |
| `INDIRECT_GOTO_STMT` (211) | statement | An indirect goto statement. |
| `ASM_STMT` (215) | statement | A GCC inline assembly statement extension. |
| `OBJC_AT_TRY_STMT` (216) | statement | Objective-C's overall \@try-\@catch-\@finally statement. |
| `OBJC_AT_CATCH_STMT` (217) | statement | Objective-C's \@catch statement. |
| `OBJC_AT_FINALLY_STMT` (218) | statement | Objective-C's \@finally statement. |
| `OBJC_AT_THROW_STMT` (219) | statement | Objective-C's \@throw statement. |
| `OBJC_AT_SYNCHRONIZED_STMT` (220) | statement | Objective-C's \@synchronized statement. |
| `OBJC_AUTORELEASE_POOL_STMT` (221) | statement | Objective-C's autorelease pool statement. |
| `OBJC_FOR_COLLECTION_STMT` (222) | statement | Objective-C's collection statement. |
| `SEH_TRY_STMT` (226) | statement | Windows Structured Exception Handling's try statement. |
| `SEH_EXCEPT_STMT` (227) | statement | Windows Structured Exception Handling's except statement. |
| `SEH_FINALLY_STMT` (228) | statement | Windows Structured Exception Handling's finally statement. |
| `MS_ASM_STMT` (229) | statement | A MS inline assembly statement extension. |
| `NULL_STMT` (230) | statement | The null statement ";": |
| `DECL_STMT` (231) | statement | Adaptor class for mixing declarations with statements and expressions. |
| `OMP_PARALLEL_DIRECTIVE` (232) | statement | OpenMP parallel directive. |
| `OMP_SIMD_DIRECTIVE` (233) | statement | OpenMP SIMD directive. |
| `OMP_FOR_DIRECTIVE` (234) | statement | OpenMP for directive. |
| `OMP_SECTIONS_DIRECTIVE` (235) | statement | OpenMP sections directive. |
| `OMP_SECTION_DIRECTIVE` (236) | statement | OpenMP section directive. |
| `OMP_SINGLE_DIRECTIVE` (237) | statement | OpenMP single directive. |
| `OMP_PARALLEL_FOR_DIRECTIVE` (238) | statement | OpenMP parallel for directive. |
| `OMP_PARALLEL_SECTIONS_DIRECTIVE` (239) | statement | OpenMP parallel sections directive. |
| `OMP_TASK_DIRECTIVE` (240) | statement | OpenMP task directive. |
| `OMP_MASTER_DIRECTIVE` (241) | statement | OpenMP master directive. |
| `OMP_CRITICAL_DIRECTIVE` (242) | statement | OpenMP critical directive. |
| `OMP_TASKYIELD_DIRECTIVE` (243) | statement | OpenMP taskyield directive. |
| `OMP_BARRIER_DIRECTIVE` (244) | statement | OpenMP barrier directive. |
| `OMP_TASKWAIT_DIRECTIVE` (245) | statement | OpenMP taskwait directive. |
| `OMP_FLUSH_DIRECTIVE` (246) | statement | OpenMP flush directive. |
| `SEH_LEAVE_STMT` (247) | statement | Windows Structured Exception Handling's leave statement. |
| `OMP_ORDERED_DIRECTIVE` (248) | statement | OpenMP ordered directive. |
| `OMP_ATOMIC_DIRECTIVE` (249) | statement | OpenMP atomic directive. |
| `OMP_FOR_SIMD_DIRECTIVE` (250) | statement | OpenMP for SIMD directive. |
| `OMP_PARALLELFORSIMD_DIRECTIVE` (251) | statement | OpenMP parallel for SIMD directive. |
| `OMP_TARGET_DIRECTIVE` (252) | statement | OpenMP target directive. |
| `OMP_TEAMS_DIRECTIVE` (253) | statement | OpenMP teams directive. |
| `OMP_TASKGROUP_DIRECTIVE` (254) | statement | OpenMP taskgroup directive. |
| `OMP_CANCELLATION_POINT_DIRECTIVE` (255) | statement | OpenMP cancellation point directive. |
| `OMP_CANCEL_DIRECTIVE` (256) | statement | OpenMP cancel directive. |
| `OMP_TARGET_DATA_DIRECTIVE` (257) | statement | OpenMP target data directive. |
| `OMP_TASK_LOOP_DIRECTIVE` (258) | statement | OpenMP taskloop directive. |
| `OMP_TASK_LOOP_SIMD_DIRECTIVE` (259) | statement | OpenMP taskloop simd directive. |
| `OMP_DISTRIBUTE_DIRECTIVE` (260) | statement | OpenMP distribute directive. |
| `OMP_TARGET_ENTER_DATA_DIRECTIVE` (261) | statement | OpenMP target enter data directive. |
| `OMP_TARGET_EXIT_DATA_DIRECTIVE` (262) | statement | OpenMP target exit data directive. |
| `OMP_TARGET_PARALLEL_DIRECTIVE` (263) | statement | OpenMP target parallel directive. |
| `OMP_TARGET_PARALLELFOR_DIRECTIVE` (264) | statement | OpenMP target parallel for directive. |
| `OMP_TARGET_UPDATE_DIRECTIVE` (265) | statement | OpenMP target update directive. |
| `OMP_DISTRIBUTE_PARALLELFOR_DIRECTIVE` (266) | statement | OpenMP distribute parallel for directive. |
| `OMP_DISTRIBUTE_PARALLEL_FOR_SIMD_DIRECTIVE` (267) | statement | OpenMP distribute parallel for simd directive. |
| `OMP_DISTRIBUTE_SIMD_DIRECTIVE` (268) | statement | OpenMP distribute simd directive. |
| `OMP_TARGET_PARALLEL_FOR_SIMD_DIRECTIVE` (269) | statement | OpenMP target parallel for simd directive. |
| `OMP_TARGET_SIMD_DIRECTIVE` (270) | statement | OpenMP target simd directive. |
| `OMP_TEAMS_DISTRIBUTE_DIRECTIVE` (271) | statement | OpenMP teams distribute directive. |
| `OMP_TEAMS_DISTRIBUTE_SIMD_DIRECTIVE` (272) | statement | OpenMP teams distribute simd directive. |
| `OMP_TEAMS_DISTRIBUTE_PARALLEL_FOR_SIMD_DIRECTIVE` (273) | statement | OpenMP teams distribute parallel for simd directive. |
| `OMP_TEAMS_DISTRIBUTE_PARALLEL_FOR_DIRECTIVE` (274) | statement | OpenMP teams distribute parallel for directive. |
| `OMP_TARGET_TEAMS_DIRECTIVE` (275) | statement | OpenMP target teams directive. |
| `OMP_TARGET_TEAMS_DISTRIBUTE_DIRECTIVE` (276) | statement | OpenMP target teams distribute directive. |
| `OMP_TARGET_TEAMS_DISTRIBUTE_PARALLEL_FOR_DIRECTIVE` (277) | statement | OpenMP target teams distribute parallel for directive. |
| `OMP_TARGET_TEAMS_DISTRIBUTE_PARALLEL_FOR_SIMD_DIRECTIVE` (278) | statement | OpenMP target teams distribute parallel for simd directive. |
| `OMP_TARGET_TEAMS_DISTRIBUTE_SIMD_DIRECTIVE` (279) | statement | OpenMP target teams distribute simd directive. |
| `BUILTIN_BIT_CAST_EXPR` (280) | statement | C++2a std::bit_cast expression. |
| `OMP_MASTER_TASK_LOOP_DIRECTIVE` (281) | statement | OpenMP master taskloop directive. |
| `OMP_PARALLEL_MASTER_TASK_LOOP_DIRECTIVE` (282) | statement | OpenMP parallel master taskloop directive. |
| `OMP_MASTER_TASK_LOOP_SIMD_DIRECTIVE` (283) | statement | OpenMP master taskloop simd directive. |
| `OMP_PARALLEL_MASTER_TASK_LOOP_SIMD_DIRECTIVE` (284) | statement | OpenMP parallel master taskloop simd directive. |
| `OMP_PARALLEL_MASTER_DIRECTIVE` (285) | statement | OpenMP parallel master directive. |
| `OMP_DEPOBJ_DIRECTIVE` (286) | statement | OpenMP depobj directive. |
| `OMP_SCAN_DIRECTIVE` (287) | statement | OpenMP scan directive. |
| `OMP_TILE_DIRECTIVE` (288) | statement | OpenMP tile directive. |
| `OMP_CANONICAL_LOOP` (289) | statement | OpenMP canonical loop. |
| `OMP_INTEROP_DIRECTIVE` (290) | statement | OpenMP interop directive. |
| `OMP_DISPATCH_DIRECTIVE` (291) | statement | OpenMP dispatch directive. |
| `OMP_MASKED_DIRECTIVE` (292) | statement | OpenMP masked directive. |
| `OMP_UNROLL_DIRECTIVE` (293) | statement | OpenMP unroll directive. |
| `OMP_META_DIRECTIVE` (294) | statement | OpenMP metadirective directive. |
| `OMP_GENERIC_LOOP_DIRECTIVE` (295) | statement | OpenMP loop directive. |
| `OMP_TEAMS_GENERIC_LOOP_DIRECTIVE` (296) | statement | OpenMP teams loop directive. |
| `OMP_TARGET_TEAMS_GENERIC_LOOP_DIRECTIVE` (297) | statement | OpenMP target teams loop directive. |
| `OMP_PARALLEL_GENERIC_LOOP_DIRECTIVE` (298) | statement | OpenMP parallel loop directive. |
| `OMP_TARGET_PARALLEL_GENERIC_LOOP_DIRECTIVE` (299) | statement | OpenMP target parallel loop directive. |
| `OMP_PARALLEL_MASKED_DIRECTIVE` (300) | statement | OpenMP parallel masked directive. |
| `OMP_MASKED_TASK_LOOP_DIRECTIVE` (301) | statement | OpenMP masked taskloop directive. |
| `OMP_MASKED_TASK_LOOP_SIMD_DIRECTIVE` (302) | statement | OpenMP masked taskloop simd directive. |
| `OMP_PARALLEL_MASKED_TASK_LOOP_DIRECTIVE` (303) | statement | OpenMP parallel masked taskloop directive. |
| `OMP_PARALLEL_MASKED_TASK_LOOP_SIMD_DIRECTIVE` (304) | statement | OpenMP parallel masked taskloop simd directive. |
| `OMP_ERROR_DIRECTIVE` (305) | statement | OpenMP error directive. |
| `OMP_SCOPE_DIRECTIVE` (306) | statement | OpenMP scope directive. |
| `OMP_STRIPE_DIRECTIVE` (310) | statement | OpenMP assume directive. |
| `OPEN_ACC_COMPUTE_DIRECTIVE` (320) | statement | OpenACC Compute Construct. |
| `UNEXPOSED_ATTR` (400) | attribute | An attribute whose specific kind is not exposed via this interface. |
| `IB_ACTION_ATTR` (401) | attribute |  |
| `IB_OUTLET_ATTR` (402) | attribute |  |
| `IB_OUTLET_COLLECTION_ATTR` (403) | attribute |  |
| `CXX_FINAL_ATTR` (404) | attribute |  |
| `CXX_OVERRIDE_ATTR` (405) | attribute |  |
| `ANNOTATE_ATTR` (406) | attribute |  |
| `ASM_LABEL_ATTR` (407) | attribute |  |
| `PACKED_ATTR` (408) | attribute |  |
| `PURE_ATTR` (409) | attribute |  |
| `CONST_ATTR` (410) | attribute |  |
| `NODUPLICATE_ATTR` (411) | attribute |  |
| `CUDACONSTANT_ATTR` (412) | attribute |  |
| `CUDADEVICE_ATTR` (413) | attribute |  |
| `CUDAGLOBAL_ATTR` (414) | attribute |  |
| `CUDAHOST_ATTR` (415) | attribute |  |
| `CUDASHARED_ATTR` (416) | attribute |  |
| `VISIBILITY_ATTR` (417) | attribute |  |
| `DLLEXPORT_ATTR` (418) | attribute |  |
| `DLLIMPORT_ATTR` (419) | attribute |  |
| `NS_RETURNS_RETAINED` (420) | attribute |  |
| `NS_RETURNS_NOT_RETAINED` (421) | attribute |  |
| `NS_RETURNS_AUTORELEASED` (422) | attribute |  |
| `NS_CONSUMES_SELF` (423) | attribute |  |
| `NS_CONSUMED` (424) | attribute |  |
| `OBJC_EXCEPTION` (425) | attribute |  |
| `OBJC_NSOBJECT` (426) | attribute |  |
| `OBJC_INDEPENDENT_CLASS` (427) | attribute |  |
| `OBJC_PRECISE_LIFETIME` (428) | attribute |  |
| `OBJC_RETURNS_INNER_POINTER` (429) | attribute |  |
| `OBJC_REQUIRES_SUPER` (430) | attribute |  |
| `OBJC_ROOT_CLASS` (431) | attribute |  |
| `OBJC_SUBCLASSING_RESTRICTED` (432) | attribute |  |
| `OBJC_EXPLICIT_PROTOCOL_IMPL` (433) | attribute |  |
| `OBJC_DESIGNATED_INITIALIZER` (434) | attribute |  |
| `OBJC_RUNTIME_VISIBLE` (435) | attribute |  |
| `OBJC_BOXABLE` (436) | attribute |  |
| `FLAG_ENUM` (437) | attribute |  |
| `CONVERGENT_ATTR` (438) | attribute |  |
| `WARN_UNUSED_ATTR` (439) | attribute |  |
| `WARN_UNUSED_RESULT_ATTR` (440) | attribute |  |
| `ALIGNED_ATTR` (441) | attribute |  |
| `PREPROCESSING_DIRECTIVE` (500) | preprocessing |  |
| `MACRO_DEFINITION` (501) | preprocessing |  |
| `MACRO_INSTANTIATION` (502) | preprocessing |  |
| `MODULE_IMPORT_DECL` (600) | declaration | A module import declaration. |
| `TYPE_ALIAS_TEMPLATE_DECL` (601) | declaration |  |
| `STATIC_ASSERT` (602) | declaration | A static_assert or _Static_assert node |
| `FRIEND_DECL` (603) | declaration | a friend declaration. |
| `CONCEPT_DECL` (604) | declaration | a concept declaration. |
| `OVERLOAD_CANDIDATE` (700) | other | A code completion overload candidate. |

<a id="type-kinds"></a>

## Type kinds

What a type is. The extractor mostly keeps a type's spelling (`sig`, `type`) and looks at its kind only to see through pointers.

Offered by: enum CXTypeKind (Index.h); clang.cindex.TypeKind

### Consumed (1)

| Element | Meaning | Used for | Feeds | In |
|---|---|---|---|---|
| `POINTER` (101) |  | A write through a pointer, or a call through one, is told from a write to the variable itself. |  | extract.py |

### Offered, not consumed (112)

| Element | Category | Meaning |
|---|---|---|
| `INVALID` (0) | other | Represents an invalid type (e.g., where no type is available). |
| `UNEXPOSED` (1) | other | A type whose specific kind is not exposed via this interface. |
| `VOID` (2) | builtin |  |
| `BOOL` (3) | builtin |  |
| `CHAR_U` (4) | builtin |  |
| `UCHAR` (5) | builtin |  |
| `CHAR16` (6) | builtin |  |
| `CHAR32` (7) | builtin |  |
| `USHORT` (8) | builtin |  |
| `UINT` (9) | builtin |  |
| `ULONG` (10) | builtin |  |
| `ULONGLONG` (11) | builtin |  |
| `UINT128` (12) | builtin |  |
| `CHAR_S` (13) | builtin |  |
| `SCHAR` (14) | builtin |  |
| `WCHAR` (15) | builtin |  |
| `SHORT` (16) | builtin |  |
| `INT` (17) | builtin |  |
| `LONG` (18) | builtin |  |
| `LONGLONG` (19) | builtin |  |
| `INT128` (20) | builtin |  |
| `FLOAT` (21) | builtin |  |
| `DOUBLE` (22) | builtin |  |
| `LONGDOUBLE` (23) | builtin |  |
| `NULLPTR` (24) | builtin |  |
| `OVERLOAD` (25) | builtin |  |
| `DEPENDENT` (26) | builtin |  |
| `OBJCID` (27) | builtin |  |
| `OBJCCLASS` (28) | builtin |  |
| `OBJCSEL` (29) | builtin |  |
| `FLOAT128` (30) | builtin |  |
| `HALF` (31) | builtin |  |
| `FLOAT16` (32) | builtin |  |
| `IBM128` (40) | builtin |  |
| `COMPLEX` (100) | other |  |
| `BLOCKPOINTER` (102) | other |  |
| `LVALUEREFERENCE` (103) | other |  |
| `RVALUEREFERENCE` (104) | other |  |
| `RECORD` (105) | other |  |
| `ENUM` (106) | other |  |
| `TYPEDEF` (107) | other |  |
| `OBJCINTERFACE` (108) | other |  |
| `OBJCOBJECTPOINTER` (109) | other |  |
| `FUNCTIONNOPROTO` (110) | other |  |
| `FUNCTIONPROTO` (111) | other |  |
| `CONSTANTARRAY` (112) | other |  |
| `VECTOR` (113) | other |  |
| `INCOMPLETEARRAY` (114) | other |  |
| `VARIABLEARRAY` (115) | other |  |
| `DEPENDENTSIZEDARRAY` (116) | other |  |
| `MEMBERPOINTER` (117) | other |  |
| `AUTO` (118) | other |  |
| `ELABORATED` (119) | other | Represents a type that was referred to using an elaborated type keyword. |
| `PIPE` (120) | other |  |
| `OCLIMAGE1DRO` (121) | other |  |
| `OCLIMAGE1DARRAYRO` (122) | other |  |
| `OCLIMAGE1DBUFFERRO` (123) | other |  |
| `OCLIMAGE2DRO` (124) | other |  |
| `OCLIMAGE2DARRAYRO` (125) | other |  |
| `OCLIMAGE2DDEPTHRO` (126) | other |  |
| `OCLIMAGE2DARRAYDEPTHRO` (127) | other |  |
| `OCLIMAGE2DMSAARO` (128) | other |  |
| `OCLIMAGE2DARRAYMSAARO` (129) | other |  |
| `OCLIMAGE2DMSAADEPTHRO` (130) | other |  |
| `OCLIMAGE2DARRAYMSAADEPTHRO` (131) | other |  |
| `OCLIMAGE3DRO` (132) | other |  |
| `OCLIMAGE1DWO` (133) | other |  |
| `OCLIMAGE1DARRAYWO` (134) | other |  |
| `OCLIMAGE1DBUFFERWO` (135) | other |  |
| `OCLIMAGE2DWO` (136) | other |  |
| `OCLIMAGE2DARRAYWO` (137) | other |  |
| `OCLIMAGE2DDEPTHWO` (138) | other |  |
| `OCLIMAGE2DARRAYDEPTHWO` (139) | other |  |
| `OCLIMAGE2DMSAAWO` (140) | other |  |
| `OCLIMAGE2DARRAYMSAAWO` (141) | other |  |
| `OCLIMAGE2DMSAADEPTHWO` (142) | other |  |
| `OCLIMAGE2DARRAYMSAADEPTHWO` (143) | other |  |
| `OCLIMAGE3DWO` (144) | other |  |
| `OCLIMAGE1DRW` (145) | other |  |
| `OCLIMAGE1DARRAYRW` (146) | other |  |
| `OCLIMAGE1DBUFFERRW` (147) | other |  |
| `OCLIMAGE2DRW` (148) | other |  |
| `OCLIMAGE2DARRAYRW` (149) | other |  |
| `OCLIMAGE2DDEPTHRW` (150) | other |  |
| `OCLIMAGE2DARRAYDEPTHRW` (151) | other |  |
| `OCLIMAGE2DMSAARW` (152) | other |  |
| `OCLIMAGE2DARRAYMSAARW` (153) | other |  |
| `OCLIMAGE2DMSAADEPTHRW` (154) | other |  |
| `OCLIMAGE2DARRAYMSAADEPTHRW` (155) | other |  |
| `OCLIMAGE3DRW` (156) | other |  |
| `OCLSAMPLER` (157) | other |  |
| `OCLEVENT` (158) | other |  |
| `OCLQUEUE` (159) | other |  |
| `OCLRESERVEID` (160) | other |  |
| `OBJCOBJECT` (161) | other |  |
| `OBJCTYPEPARAM` (162) | other |  |
| `ATTRIBUTED` (163) | other |  |
| `OCLINTELSUBGROUPAVCMCEPAYLOAD` (164) | other |  |
| `OCLINTELSUBGROUPAVCIMEPAYLOAD` (165) | other |  |
| `OCLINTELSUBGROUPAVCREFPAYLOAD` (166) | other |  |
| `OCLINTELSUBGROUPAVCSICPAYLOAD` (167) | other |  |
| `OCLINTELSUBGROUPAVCMCERESULT` (168) | other |  |
| `OCLINTELSUBGROUPAVCIMERESULT` (169) | other |  |
| `OCLINTELSUBGROUPAVCREFRESULT` (170) | other |  |
| `OCLINTELSUBGROUPAVCSICRESULT` (171) | other |  |
| `OCLINTELSUBGROUPAVCIMERESULTSINGLEREFERENCESTREAMOUT` (172) | other |  |
| `OCLINTELSUBGROUPAVCIMERESULTSDUALREFERENCESTREAMOUT` (173) | other |  |
| `OCLINTELSUBGROUPAVCIMERESULTSSINGLEREFERENCESTREAMIN` (174) | other |  |
| `OCLINTELSUBGROUPAVCIMEDUALREFERENCESTREAMIN` (175) | other |  |
| `EXTVECTOR` (176) | other |  |
| `ATOMIC` (177) | other |  |
| `BTFTAGATTRIBUTED` (178) | other |  |

<a id="tu-api"></a>

## Translation unit

Offered by: clang.cindex.TranslationUnit

### Consumed (2)

| Element | Meaning | Used for | Feeds | In |
|---|---|---|---|---|
| `cursor` | Retrieve the cursor that represents the given translation unit. | The root cursor; the walk starts at its children. |  | extract.py |
| `diagnostics` | Return an iterable (and indexable) object containing the diagnostics. | Errors (severity Error and above) are counted in the tu record; the first 20 are kept. |  | extract.py |

### Offered, not consumed (10)

| Element | Meaning |
|---|---|
| `codeComplete` | Code complete in this translation unit. |
| `get_extent` | Obtain a SourceRange from this translation unit. |
| `get_file` | Obtain a File from this translation unit. |
| `get_includes` | Return an iterable sequence of FileInclusion objects that describe the sequence of inclusions in a translation unit. *Not used on purpose: it lists only headers actually entered, so a repeated #include is missing (graph gap 2026-11-29); INCLUSION_DIRECTIVE cursors are read instead.* |
| `get_location` | Obtain a SourceLocation for a file in this translation unit. |
| `get_tokens` | Obtain tokens in this translation unit. |
| `process_unsaved_files` |  |
| `reparse` | Reparse an already parsed translation unit. |
| `save` | Saves the TranslationUnit to a file. |
| `spelling` | Get the original translation unit source file name. |

<a id="cursor-api"></a>

## Cursor properties and methods

Offered by: clang.cindex.Cursor

### Consumed (22)

| Element | Meaning | Used for | Feeds | In |
|---|---|---|---|---|
| `access_specifier` |  | access on members and on inherits edges. | code:inherits | extract.py |
| `extent` |  | File, line and end of a symbol; call and reference sites; byte offsets for control flow. |  | extract.py, flow.py |
| `get_arguments` |  | Walking the tree; arguments of calls; tokens of a condition; hash keys to remember a cursor within one translation unit. |  | extract.py |
| `get_children` |  | Walking the tree; arguments of calls; tokens of a condition; hash keys to remember a cursor within one translation unit. |  | extract.py, flow.py |
| `get_included_file` |  | The header an #include line resolved to. | code:includes | extract.py |
| `get_tokens` |  | Walking the tree; arguments of calls; tokens of a condition; hash keys to remember a cursor within one translation unit. |  | flow.py |
| `get_usr` |  | Identity of every symbol across translation units and runs. | code:Symbol, code:External | extract.py |
| `hash` |  | Walking the tree; arguments of calls; tokens of a condition; hash keys to remember a cursor within one translation unit. |  | extract.py |
| `is_const_method` |  | flags on function sym records. | code:Function | extract.py |
| `is_definition` |  | def on sym records; only definitions get metrics and control flow. |  | extract.py |
| `is_pure_virtual_method` |  | flags on function sym records. | code:Function | extract.py |
| `is_static_method` |  | flags on function sym records. | code:Function | extract.py |
| `is_virtual_method` |  | flags on function sym records. | code:Function | extract.py |
| `kind` |  | Every dispatch in the walk. |  | extract.py, flow.py |
| `location` |  | File, line and end of a symbol; call and reference sites; byte offsets for control flow. |  | extract.py, flow.py |
| `referenced` |  | What a call, type reference or name refers to: the far end of calls, uses_type, references, reads and writes. | code:calls, code:uses_type, code:references, code:External | extract.py, flow.py |
| `result_type` |  | Type spellings: sig of functions, type of fields, variables and aliases. |  | flow.py |
| `semantic_parent` |  | The parent USR of a symbol, and its qualified name. | code:contains_sym | extract.py, flow.py |
| `spelling` |  | Names (name, and qname built along semantic parents). | code:Symbol | extract.py, flow.py |
| `storage_class` |  | Function-local static tables still give init records. |  | extract.py |
| `type` |  | Type spellings: sig of functions, type of fields, variables and aliases. |  | extract.py |
| `walk_preorder` |  | Walking the tree; arguments of calls; tokens of a condition; hash keys to remember a cursor within one translation unit. |  | flow.py |

### Offered, not consumed (45)

| Element | Meaning |
|---|---|
| `availability` |  |
| `binary_operator` |  |
| `brief_comment` |  |
| `canonical` |  |
| `displayname` |  |
| `enum_type` |  |
| `enum_value` |  |
| `exception_specification_kind` |  |
| `get_base_offsetof` |  |
| `get_bitfield_width` |  |
| `get_definition` |  |
| `get_field_offsetof` |  |
| `get_num_template_arguments` |  |
| `get_template_argument_kind` |  |
| `get_template_argument_type` |  |
| `get_template_argument_unsigned_value` |  |
| `get_template_argument_value` |  |
| `has_attrs` |  |
| `is_abstract_record` |  |
| `is_anonymous` |  |
| `is_anonymous_record_decl` |  |
| `is_bitfield` |  |
| `is_converting_constructor` |  |
| `is_copy_assignment_operator_method` |  |
| `is_copy_constructor` |  |
| `is_default_constructor` |  |
| `is_default_method` |  |
| `is_deleted_method` |  |
| `is_explicit_method` |  |
| `is_move_assignment_operator_method` |  |
| `is_move_constructor` |  |
| `is_mutable_field` |  |
| `is_null` |  |
| `is_scoped_enum` |  |
| `is_virtual_base` |  |
| `lexical_parent` |  |
| `linkage` |  |
| `mangled_name` |  *USRs are used for identity instead.* |
| `objc_type_encoding` |  |
| `pretty_printed` |  |
| `raw_comment` |  *Doxygen comments are not read (extraction-tools.md §3, blind spot 7).* |
| `specialized_template` |  |
| `tls_kind` |  |
| `translation_unit` |  |
| `underlying_typedef_type` |  |

<a id="type-api"></a>

## Type properties and methods

Offered by: clang.cindex.Type

### Consumed (3)

| Element | Meaning | Used for | Feeds | In |
|---|---|---|---|---|
| `get_declaration` | Return the cursor for the declaration of the given type. | The declaration behind a type when a reference has none (uses_type). | code:uses_type | extract.py |
| `kind` | Return the kind of this type. | Pointer or not. |  | extract.py, flow.py |
| `spelling` | Retrieve the spelling of this Type. | sig and type values. |  | extract.py, flow.py |

### Offered, not consumed (30)

| Element | Meaning |
|---|---|
| `argument_types` | Retrieve a container for the non-variadic arguments for this type. |
| `element_count` | Retrieve the number of elements in this type. |
| `element_type` | Retrieve the Type of elements within this Type. |
| `get_address_space` |  |
| `get_align` | Retrieve the alignment of the record. |
| `get_array_element_type` | Retrieve the type of the elements of the array type. |
| `get_array_size` | Retrieve the size of the constant array. |
| `get_bases` | Return an iterator for accessing the base classes of this type. |
| `get_canonical` | Return the canonical type for a Type. |
| `get_class_type` | Retrieve the class type of the member pointer type. |
| `get_exception_specification_kind` | Return the kind of the exception specification; a value from the ExceptionSpecificationKind enumeration. |
| `get_fields` | Return an iterator for accessing the fields of this type. |
| `get_fully_qualified_name` | Get the fully qualified name for a type. |
| `get_methods` | Return an iterator for accessing the methods of this type. |
| `get_named_type` | Retrieve the type named by the qualified-id. |
| `get_num_template_arguments` |  |
| `get_offset` | Retrieve the offset of a field in the record. |
| `get_pointee` | For pointer types, returns the type of the pointee. |
| `get_ref_qualifier` | Retrieve the ref-qualifier of the type. |
| `get_result` | Retrieve the result type associated with a function type. |
| `get_size` | Retrieve the size of the record. |
| `get_template_argument_type` |  |
| `get_typedef_name` |  |
| `is_const_qualified` | Determine whether a Type has the "const" qualifier set. |
| `is_function_variadic` | Determine whether this function Type is a variadic function type. |
| `is_pod` | Determine whether this Type represents plain old data (POD). |
| `is_restrict_qualified` | Determine whether a Type has the "restrict" qualifier set. |
| `is_volatile_qualified` | Determine whether a Type has the "volatile" qualifier set. |
| `pretty_printed` | Pretty-prints this Type with the given PrintingPolicy |
| `translation_unit` | The TranslationUnit to which this Type is associated. |

<a id="diagnostic-api"></a>

## Diagnostics

Offered by: clang.cindex.Diagnostic

### Consumed (4)

| Element | Meaning | Used for | Feeds | In |
|---|---|---|---|---|
| `Error` |  | Only errors and fatals are kept. |  | extract.py |
| `location` |  | file:line: message, in the tu record. |  | extract.py, flow.py |
| `severity` |  | Only errors and fatals are kept. |  | extract.py |
| `spelling` |  | file:line: message, in the tu record. |  | extract.py, flow.py |

### Offered, not consumed (12)

| Element | Meaning |
|---|---|
| `Fatal` |  |
| `Ignored` |  |
| `Note` |  |
| `Warning` |  |
| `category_name` | The string name of the category for this diagnostic. |
| `category_number` | The category number for this diagnostic or 0 if unavailable. |
| `children` |  |
| `disable_option` | The command-line option that disables this diagnostic. |
| `fixits` |  |
| `format` | Format this diagnostic for display. |
| `option` | The command-line option that enables this diagnostic. |
| `ranges` |  |

<a id="location-api"></a>

## Source locations

Offered by: clang.cindex.SourceLocation

### Consumed (4)

| Element | Meaning | Used for | Feeds | In |
|---|---|---|---|---|
| `column` | Get the column represented by this source location. | Where: file, line and call sites (file:line:col). |  | extract.py |
| `file` | Get the file represented by this source location. | Where: file, line and call sites (file:line:col). |  | extract.py, flow.py |
| `line` | Get the line represented by this source location. | Where: file, line and call sites (file:line:col). |  | extract.py, flow.py |
| `offset` | Get the file offset represented by this source location. | Byte offsets: comparing extents, and source text between statements in control flow. |  | extract.py, flow.py |

### Offered, not consumed (1)

| Element | Meaning |
|---|---|
| `is_in_system_header` | Returns true if the given source location is in a system header. |

<a id="range-api"></a>

## Source ranges (extents)

Offered by: clang.cindex.SourceRange

### Consumed (2)

| Element | Meaning | Used for | Feeds | In |
|---|---|---|---|---|
| `end` | Return a SourceLocation representing the last character within a source range. | Begin and end of an extent. |  | extract.py, flow.py |
| `start` | Return a SourceLocation representing the first character within a source range. | Begin and end of an extent. |  | extract.py, flow.py |

<a id="token-api"></a>

## Tokens

Offered by: clang.cindex.Token

### Consumed (1)

| Element | Meaning | Used for | Feeds | In |
|---|---|---|---|---|
| `spelling` | The spelling of this token. | Token text (is a condition the literal 0?). |  | extract.py, flow.py |

### Offered, not consumed (4)

| Element | Meaning |
|---|---|
| `cursor` | The Cursor this Token corresponds to. |
| `extent` | The SourceRange this Token occupies. |
| `kind` | Obtain the TokenKind of the current token. |
| `location` | The SourceLocation this Token occurs at. |

<a id="inclusion-api"></a>

## Inclusions (TranslationUnit.get_includes)

Offered by: clang.cindex.FileInclusion

### Offered, not consumed (1)

| Element | Meaning |
|---|---|
| `is_input_file` | True if the included file is the input file. |

<a id="file-api"></a>

## Files

Offered by: clang.cindex.File

### Consumed (1)

| Element | Meaning | Used for | Feeds | In |
|---|---|---|---|---|
| `name` | Return the complete file and path name of the file. | The file path, made relative to the checkout. | code:File, code:Module, code:module_contains | extract.py, flow.py |

### Offered, not consumed (1)

| Element | Meaning |
|---|---|
| `time` | Return the last modification time of the file. |

<a id="c-api"></a>

## C API outside the bindings

Functions the Python bindings do not wrap. The extractor calls two of them through ctypes; the others are listed because they would give facts the graph lacks (hand-picked, not complete: the C API has several hundred functions).

Offered by: clang-c/Index.h

### Consumed (3)

| Element | Meaning | Used for | Feeds | In |
|---|---|---|---|---|
| `clang_getOverriddenCursors` | Determine the set of methods that are overridden by the given method. | The methods a method directly overrides. | code:overrides | extract.py |
| `clang_disposeOverriddenCursors` | Free the set of overridden cursors returned by clang_getOverriddenCursors(). | Frees what clang_getOverriddenCursors returned. |  | extract.py |
| `clang_getClangVersion` | Return a version string, suitable for showing to a user, but not intended to be parsed (the format is not guaranteed to be stable). | The library's version, compared with the project compiler's x.y.z before a run (they must match) and kept in the run record. | code:Run | toolchain.py |

### Offered, not consumed (6)

| Element | Meaning |
|---|---|
| `clang_indexSourceFile` | Index the given source file and the translation unit corresponding to that file via callbacks implemented through IndexerCallbacks. *The indexing API: declarations and references as events, including macro expansions and implicit references, which the cursor walk does not see (extraction-tools.md §3, blind spot 1).* |
| `clang_Cursor_getCommentRange` | Given a cursor that represents a declaration, return the associated comment's source range. |
| `clang_Cursor_isMacroFunctionLike` | Determine whether a CXCursor that is a macro, is function like. |
| `clang_Cursor_isMacroBuiltin` | Determine whether a CXCursor that is a macro, is a builtin one. |
| `clang_getCursorReferenceNameRange` | Given a cursor that references something else, return the source range covering that reference. |
| `clang_Cursor_getVarDeclInitializer` | If cursor refers to a variable declaration and it has initializer returns cursor referring to the initializer otherwise return null cursor. |
