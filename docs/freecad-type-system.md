# FreeCAD type system in the knowledge graph

> Evidence: FreeCAD `226841e6cd` (weekly-2026.11.26), codegraph run `2026-11-30b`, checked
> on 2026-11-30 with read-only Cypher against codegraph's Neo4j and `grep` over the source.
> Structured data: `packages/freecad-types/linkml/freecad_types.yaml` (checked against the code
> by its tests). Both parts are built: `cg-lift-types` (graph-derived) and
> `cg-scan-types` (source text), in codegraph `packages/freecad-types`. Normal use:
> `cg-load --run <run> --lift-types --scan-types`.

## What FreeCAD registers, and where the graph sees it

| FreeCAD concept | How FreeCAD registers it | In codegraph's facts? | Schema element |
|---|---|---|---|
| Document object type | `PROPERTY_SOURCE*(Type, Parent)` - 705 registrations | Yes: type name = `Class.qname` for 85%; the registered parent is an `INHERITS` base in 98% of those | `DocumentObjectType` |
| `*Python` base type | `PROPERTY_SOURCE_TEMPLATE` on a `FeaturePythonT<>` typedef - 103 names | Only as a `Type` node under its name; the template is not recorded | `DocumentObjectType {python_base}` |
| Python feature type | Proxy class + `addObject("<*Python base>")` | `PyClass` yes; the base type no | `DocumentObjectType {origin: python}` + `BASED_ON` |
| Extension | `EXTENSION_PROPERTY_SOURCE` - 75 | Yes: 44 classes deriving `App::Extension` that are not objects / view providers (24 app, 20 gui) | `ExtensionType {layer}` |
| View provider type | class deriving `Gui::ViewProvider` - 253 | Yes | `ViewProviderType` |
| Object -> view provider | `getViewProviderName()` returns a string - 294 overrides | **No** (string in a method body) | `HAS_VIEW_PROVIDER` |
| Property type | class deriving `App::Property` - 146 | Yes | `PropertyType` |
| Declared property | C++ member field + `ADD_PROPERTY_TYPE(name, default, group, flags, doc)` - 1,197 (+228 `ADD_PROPERTY`) | Name and type yes (1,278 fields, 63 property types); group / doc **no** | `DECLARES_PROPERTY {name, group, doc}` |
| Python property | `obj.addProperty("App::Property…", name, group, doc)` - 479 | **No** (call arguments) | `DECLARES_PROPERTY {origin: python}` |
| Workbench | `Gui.addWorkbench(<class>)` in `InitGui.py` - 22; `GetClassName()` -> C++ `Gui::Workbench` subclass (18) or `Gui::PythonWorkbench` | `PyClass` yes; registration and class name no | `Workbench`, `GUI_CLASS` |

## Two tools, split by where the facts come from

1. **`freecad-type-extractor` - graph only.** Cypher over codegraph's facts: the four type
   kinds by derivation from their root classes, `DERIVES_FROM`, `HAS_EXTENSION`, C++
   `DECLARES_PROPERTY` (fields whose type is a property type), and `IMPLEMENTED_BY` to
   `code:Class`.
2. **`freecad-source-scan` - source text.** Workbench registrations and `GetClassName()`,
   `getViewProviderName()` strings (inherited down the type hierarchy when not overridden),
   `ADD_PROPERTY_TYPE` group/doc, Python `addProperty` calls, the `*Python` bases, and the
   base type of Python features.

Both run after every FreeCAD `cg-load`: the reload deletes the fact nodes their links into
`code:*` point to, and the lift then replaces all of its own nodes (the scan builds on the
lift). `cg-load --lift-types --scan-types` reloads and rebuilds both in one command.

## Built: `cg-lift-types` (codegraph `packages/freecad-types`, 4e1307f)

First run on FreeCAD 226841e6cd (2 s, one transaction, idempotent):

| Written | Count | Cross-check |
|---|---|---|
| `DocumentObjectType` | 314 | = classes deriving `App::DocumentObject` |
| `ViewProviderType` | 254 | 253 subclasses + the root |
| `PropertyType` | 161 | 146 subclasses + root + 14 `*List` types recovered via the template bridge |
| `ExtensionType` | 45 | 44 + the root (24 app, 20 gui) |
| `DERIVES_FROM` | 770 | one same-kind parent for every non-root type; e.g. `PartDesign::Pad -> PartDesign::FeatureExtrude`, as its `PROPERTY_SOURCE` says |
| `HAS_EXTENSION` | 68 | direct extension bases |
| `DECLARES_PROPERTY` | 1,412 | 1,278 exact field-type matches + 134 recovered spellings |
| `IMPLEMENTED_BY` | 774 | every type -> its `Class` |

15 property-like fields stay unresolved, correctly: signals, containers of property
pointers, nested `Constraints` structs and `App::DynamicProperty`. codegraph's
`cg-check-queries` still passes 20/20 with the new labels present.

## Built: `cg-scan-types` (codegraph `packages/freecad-types`, f2c2604)

Reads source text only where the facts point (function line ranges) plus registration macros
and `InitGui.py`; refuses unless the checkout is clean and at the loaded run's revision.
First run on FreeCAD 226841e6cd (about 40 s, one transaction, idempotent):

| Written | Count | Notes |
|---|---|---|
| `*Python` base types | part of 352 new types | `PROPERTY_SOURCE_TEMPLATE`, typed like their parent, `IMPLEMENTED_BY` the `code:Type` |
| Python feature types | part of 352 new types | proxy classes with `addProperty`; view-provider proxies excluded |
| `abstract` | 8 | of 9 `PROPERTY_SOURCE_ABSTRACT*` lines; the ninth names a non-type ancestor |
| `HAS_VIEW_PROVIDER` | 358 (88 inherited) | e.g. `PartDesign::Pad -> PartDesignGui::ViewProviderPad` |
| property group / doc | 1,294 + 63 | 1,138 of 1,475 C++ declarations now carry a doc |
| Python properties | 1,446 | from 1,615 `addProperty` calls (same property in several branches) |
| `BASED_ON` | 232 | e.g. Draft `Rectangle -> Part::Part2DObjectPython` |
| `Workbench` | 22 | 13 with a C++ `GUI_CLASS`; `PROVIDES_TYPE` 508 |

Reported as unmatched, correctly: 68 `getViewProviderName` owners that are templates
(`App::FeaturePythonT`, `FeaturePythonImp`, Measure templates) or an extension; 2 returned
names that are not view-provider types; 6 Python property types that are not property types;
1 template parent and 1 workbench class (`_TEMPLATE_`, a code-generator stub) not in the graph.

**`CREATES` (2026-12-12).** The scan also links code to the types it makes objects of:
`addObject("T")`, `newObject`, `newObjectAt`, C++ `addObject<T>()` and the same calls inside command
strings, in both languages, also when the string is built in a variable first. On 7b5a47867b: 2,583
links, with 16 places not linked: 6 whose name is no registered type and 10 outside any function the
graph has. `cg-scan-types` lists the unregistered names. Docstrings, comments and code put out of use
in quotes do not count; a name put together at run time (`"Part::LinkArray" + kind`) is not seen. A
command's place is the line its string starts on. Compared place by place with `git grep` over the
Python files, each difference was one of these, or a call over several lines that grep misses.

## Pitfalls found while checking

- **Extension counts.** 295 classes derive from `App::Extension`, but most are objects or view
  providers that *use* an extension. The extension types are the 44 that are neither.
- **`*Python` bases are typedefs.** They are `code:Type`, not `code:Class`, and the graph does
  not say which template they alias; `IMPLEMENTED_BY` therefore allows `code:Type`.
- **15% of registered names are not classes.** All of them are the `*Python` typedefs above.
- **Template bases break the inheritance chain.** `App::PropertyStringList` derives from
  `App::PropertyListsT<std::string>`, recorded as an `External` named `App::PropertyListsT`;
  inside the template the real base is a template parameter (`ParentT = PropertyLists`) that
  clang cannot resolve. The lift bridges External -> class template by name and states the
  one FreeCAD default (`PropertyListsT -> PropertyLists`) explicitly.
- **Field types are spelled as written.** Inside `namespace App` a field is `PropertyString`,
  not `App::PropertyString`; the lift resolves names against the owner's namespaces.
- **`ADD_PROPERTY_TYPE` registers into the constructing class.** `Pad` and `Pocket` both set up
  `Length`, a field of `FeatureExtrude`, each with its own group and doc. Writing the doc onto
  `FeatureExtrude` would make them overwrite each other; each subclass gets its own declaration
  with `field_in: FeatureExtrude` instead (63 such).
- **Workbenches come only from module `InitGui.py` files.** Embedding examples under
  `src/Tools/embedded` register their own `BlankWorkbench`; they are not workbenches of the
  build. Workbenches without `GetClassName()` (Assembly, Test, TemplatePyMod) fall back to
  FreeCAD's Python workbench.
- **View-provider pairing is not in the graph.** It needs the source scan, and the parent's
  answer must be inherited where a type does not override `getViewProviderName()`.

## Open questions

- Should `DECLARES_PROPERTY` be inherited (materialised on subtypes) or resolved by query over
  `DERIVES_FROM`? Today: declared only where declared; resolve by query.
- Where do Python feature types' proxies register their view providers (`ViewObject.Proxy`)?
  Not yet modelled.
- Commands (`Gui::Command`, `FreeCADGui.addCommand`) and preferences are not modelled yet;
  both are likely next candidates for the workbench layer.
