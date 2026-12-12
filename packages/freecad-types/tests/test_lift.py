"""Rules of the FreeCAD type lift, on a small synthetic hierarchy that mimics FreeCAD's."""

from codegraph_freecad_types.lift import ClassFact, FieldFact, InheritsFact, build_lift


def C(q, kind="CLASS_DECL", defined=True):  # noqa: N802 - mirrors a Class node
    return ClassFact(usr="c:" + q, qname=q, kind=kind, defined=defined)


def I(sub, base, external=False):  # noqa: N802, E743 - mirrors an INHERITS edge
    return InheritsFact("c:" + sub, None if external else "c:" + base, base)


def F(owner, name, type_):  # noqa: N802 - mirrors a CONTAINS -> Field edge
    return FieldFact("c:" + owner, name, type_)


CLASSES = [
    C("App::PropertyContainer"),
    C("App::DocumentObject"),
    C("App::Extension"),
    C("App::Property"),
    C("Gui::ViewProvider"),
    C("Gui::ViewProviderExtension"),
    C("App::GroupExtension"),
    C("Gui::ViewProviderGroupExtension"),
    C("App::DocumentObjectGroup"),
    C("Part::Feature"),
    C("PartDesign::Pad"),
    C("App::PropertyLength"),
    C("App::PropertyString"),
    C("App::PropertyLists"),
    C("App::PropertyListsT", kind="CLASS_TEMPLATE"),
    C("App::PropertyStringList"),
    C("Gui::ViewProviderDocumentObjectGroup"),
    C("App::Unrelated"),
    C("App::Declared", defined=False),
]
INHERITS = [
    I("App::DocumentObject", "App::PropertyContainer"),
    I("App::Extension", "App::PropertyContainer"),
    I("Gui::ViewProvider", "App::PropertyContainer"),
    I("Gui::ViewProviderExtension", "App::Extension"),
    I("App::GroupExtension", "App::Extension"),
    I("Gui::ViewProviderGroupExtension", "Gui::ViewProviderExtension"),
    I("App::DocumentObjectGroup", "App::DocumentObject"),
    I("App::DocumentObjectGroup", "App::GroupExtension"),  # object USES an extension
    I("Part::Feature", "App::DocumentObject"),
    I("PartDesign::Pad", "Part::Feature"),
    I("App::PropertyLength", "App::Property"),
    I("App::PropertyString", "App::Property"),
    I("App::PropertyLists", "App::Property"),
    I("App::PropertyStringList", "App::PropertyListsT", external=True),  # template base
    I("Gui::ViewProviderDocumentObjectGroup", "Gui::ViewProvider"),
    I("Gui::ViewProviderDocumentObjectGroup", "Gui::ViewProviderGroupExtension"),
    I("App::Declared", "App::DocumentObject"),
]
FIELDS = [
    F("PartDesign::Pad", "Length", "App::PropertyLength"),
    F("App::DocumentObject", "Label", "PropertyString"),  # unqualified in namespace
    F("App::DocumentObjectGroup", "Names", "const App::PropertyStringList &"),
    F("App::GroupExtension", "Group", "App::PropertyLength"),  # extension declares one
    F("PartDesign::Pad", "Helper", "int"),  # not a property
    F("App::Unrelated", "X", "App::PropertyLength"),  # owner is not a type
    F("PartDesign::Pad", "Odd", "App::PropertyMystery"),  # unknown property-like
]


def lift():
    return build_lift(CLASSES, INHERITS, FIELDS)


def test_type_kinds_include_roots_and_skip_templates_and_declarations():
    t = lift().types
    assert set(t["DocumentObjectType"]) == {
        "App::DocumentObject",
        "App::DocumentObjectGroup",
        "Part::Feature",
        "PartDesign::Pad",
    }
    assert set(t["ViewProviderType"]) == {
        "Gui::ViewProvider",
        "Gui::ViewProviderDocumentObjectGroup",
    }
    assert "App::PropertyListsT" not in t["PropertyType"]  # class template
    assert "App::Declared" not in t["DocumentObjectType"]  # declaration only
    assert "App::Unrelated" not in {n for v in t.values() for n in v}


def test_extension_types_exclude_objects_and_view_providers_that_use_them():
    ext = lift().types["ExtensionType"]
    assert set(ext) == {
        "App::Extension",
        "Gui::ViewProviderExtension",
        "App::GroupExtension",
        "Gui::ViewProviderGroupExtension",
    }
    assert ext["App::GroupExtension"]["layer"] == "app"
    assert ext["Gui::ViewProviderGroupExtension"]["layer"] == "gui"


def test_template_base_is_bridged_and_default_base_applied():
    lf = lift()
    assert "App::PropertyStringList" in lf.types["PropertyType"]
    assert ("PropertyType", "App::PropertyStringList", "App::PropertyLists") in lf.derives


def test_derives_from_is_same_kind_and_extensions_are_separate():
    lf = lift()
    assert ("DocumentObjectType", "PartDesign::Pad", "Part::Feature") in lf.derives
    assert ("DocumentObjectType", "App::DocumentObjectGroup", "App::DocumentObject") in lf.derives
    assert not any(
        b == "App::GroupExtension" for _, _, b in lf.derives if _ == "DocumentObjectType"
    )
    assert (
        "DocumentObjectType",
        "App::DocumentObjectGroup",
        "App::GroupExtension",
    ) in lf.extensions
    assert (
        "ViewProviderType",
        "Gui::ViewProviderDocumentObjectGroup",
        "Gui::ViewProviderGroupExtension",
    ) in lf.extensions


def test_properties_resolve_spelling_and_skip_non_types():
    lf = lift()
    props = set(lf.properties)
    assert ("DocumentObjectType", "PartDesign::Pad", "Length", "App::PropertyLength") in props
    assert ("DocumentObjectType", "App::DocumentObject", "Label", "App::PropertyString") in props
    assert (
        "DocumentObjectType",
        "App::DocumentObjectGroup",
        "Names",
        "App::PropertyStringList",
    ) in props
    assert ("ExtensionType", "App::GroupExtension", "Group", "App::PropertyLength") in props
    assert not any(o == "App::Unrelated" for _, o, _, _ in props)
    assert not any(n in ("Helper", "Odd") for _, _, n, _ in props)
    assert lf.unresolved_property_fields == 1  # App::PropertyMystery


def test_every_type_is_bridged_to_its_class():
    lf = lift()
    assert len(lf.usr_of) == sum(len(v) for v in lf.types.values())
    assert lf.usr_of[("DocumentObjectType", "PartDesign::Pad")] == "c:PartDesign::Pad"


def test_registered_as_cg_load_post_load_step():
    from importlib.metadata import entry_points

    (ep,) = entry_points(group="codegraph.post_load", name="lift-types")
    assert ep.value == "codegraph_freecad_types.neo4j_io:lift_types"


def test_class_behind_a_template_instance_with_its_own_node():
    """``class Area : Extendable<Info>``: clang gives the instance a node, without bases."""
    instance = ClassFact("c:instance", "M::Extendable", "CLASS_DECL", True)
    lift = build_lift(
        [*CLASSES, C("M::Base"), C("M::Extendable", kind="CLASS_TEMPLATE"), instance, C("M::Area")],
        [
            *INHERITS,
            I("M::Base", "App::DocumentObject"),
            I("M::Extendable", "M::Base"),
            InheritsFact("c:M::Area", "c:instance", "M::Extendable"),
        ],
        [*FIELDS, F("M::Area", "Size", "App::PropertyLength")],
    )
    types = lift.types["DocumentObjectType"]
    assert "M::Area" in types and "M::Extendable" not in types
    assert ("DocumentObjectType", "M::Area", "M::Base") in lift.derives
    assert ("DocumentObjectType", "M::Area", "Size", "App::PropertyLength") in lift.properties
