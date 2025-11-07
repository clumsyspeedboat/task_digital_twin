import os, html, re
from flask import Flask, render_template
from rdflib import Graph, URIRef, RDF, Literal, BNode
from pyvis.network import Network

# --- resolve paths relative to this file ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_PATH = os.path.join(BASE_DIR, "data.xml")
STATIC_DIR = os.path.join(BASE_DIR, "static")

# tell Flask where templates/static are
app = Flask(__name__, template_folder=os.path.join(BASE_DIR, "templates"),
            static_folder=STATIC_DIR)

# (rest of your constants / functions unchanged) ...
COLOR_MAP = {
    "Run": "#ffcc00", "Vehicle": "#66ccff", "Scenario": "#add8e6",
    "Part": "#dddddd", "Sensor": "#ff9999", "Measurement": "#ccffcc",
    "MetricType": "#ffdddd", "MeasurementBag": "#e7d7ff",
}
VOC = "https://twin.example.com/vocab#"

# Simple prefix map for compact labels
PREFIXES = {
    "http://www.w3.org/1999/02/22-rdf-syntax-ns#": "rdf",
    "http://www.w3.org/2000/01/rdf-schema#": "rdfs",
    "http://www.w3.org/2001/XMLSchema#": "xsd",
    "https://twin.example.com/vocab#": "voc",
    "https://twin.example.com/resource/#": "res",
}

def qname(uri: str) -> str:
    for base, pfx in PREFIXES.items():
        if uri.startswith(base):
            return f"{pfx}:{uri[len(base):]}"
    # fallback: last segment
    return (uri.rsplit("#", 1)[-1] if "#" in uri else uri.rsplit("/", 1)[-1])

def color_for_node(uri: str, g: Graph) -> str:
    for _, _, cls in g.triples((URIRef(uri), RDF.type, None)):
        loc = str(cls).rsplit("#", 1)[-1]
        if loc in COLOR_MAP:
            return COLOR_MAP[loc]
    return "#eeeeee"

# no enforced hierarchical levels; allow natural physics layout

def build_instance_html(g: Graph, out_path: str, overlay_text: str | None = None):
    net = Network(height="600px", width="100%", directed=True, notebook=False, bgcolor="#ffffff")

    # Configure vis to look more RDF-like
    net.set_options("""
    {
      "nodes": {
        "shape": "ellipse",
        "font": {"face": "Segoe UI", "size": 16},
        "borderWidth": 1
      },
      "edges": {
        "arrows": {"to": {"enabled": true, "scaleFactor": 0.8}},
        "smooth": {"enabled": true, "type": "dynamic"},
        "font": {"size": 12, "align": "middle", "face": "Segoe UI"}
      },
      "physics": {"stabilization": {"enabled": true}}
    }
    """)

    # Build nodes with RDF-aware shapes
    def has_node(nid: str) -> bool:
        try:
            net.get_node(nid)
            return True
        except KeyError:
            return False

    def ensure_uri_node(u: str):
        if not has_node(u):
            net.add_node(u, label=qname(u) if u.startswith("http") else u,
                         title=u, color=color_for_node(u, g), shape="ellipse")

    def literal_id(lit: Literal) -> str:
        # Stable id for a literal node
        dt = f"^^{qname(str(lit.datatype))}" if getattr(lit, 'datatype', None) else ""
        lang = f"@{lit.language}" if getattr(lit, 'language', None) else ""
        return f"literal:{str(lit)}{dt}{lang}"

    for s, p, o in g:
        # Subject node (URI or bnode)
        if isinstance(s, URIRef):
            ensure_uri_node(str(s))
        elif isinstance(s, BNode):
            sid = f"_:{s}"
            if not has_node(sid):
                net.add_node(sid, label=sid, title=sid, shape="diamond", color="#dddddd")

        # Object node
        if isinstance(o, URIRef):
            ensure_uri_node(str(o))
        elif isinstance(o, BNode):
            oid = f"_:{o}"
            if not has_node(oid):
                net.add_node(oid, label=oid, title=oid, shape="diamond", color="#dddddd")
        elif isinstance(o, Literal):
            oid = literal_id(o)
            if not has_node(oid):
                disp = f"\"{o.value}\""
                if o.datatype:
                    disp += f"\n{qname(str(o.datatype))}"
                if o.language:
                    disp += f"@{o.language}"
                net.add_node(oid,
                             label=disp,
                             title=str(o),
                             shape="box",
                             color={"border": "#e6c200", "background": "#fffbe6"},
                             font={"face": "Consolas", "size": 14})

        # Add edge with prefixed predicate label
        src = (f"_:{s}" if isinstance(s, BNode) else str(s))
        dst = (f"_:{o}" if isinstance(o, BNode) else (literal_id(o) if isinstance(o, Literal) else str(o)))
        if src and dst:
            net.add_edge(src, dst, label=qname(str(p)))

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    net.write_html(out_path)

    if overlay_text:
        _inject_overlay(out_path, overlay_text)

def build_class_html(g: Graph, out_path: str, overlay_text: str | None = None):
    type_map, uris = {}, set()
    for s, p, o in g:
        if isinstance(s, URIRef): uris.add(str(s))
        if isinstance(o, URIRef): uris.add(str(o))
    for u in uris:
        cls = next((str(c) for _,_,c in g.triples((URIRef(u), RDF.type, None))), None)
        if cls:
            type_map[u] = qname(cls)
        else:
            type_map[u] = "Thing"

    class_edges = set()
    for s, p, o in g:
        if isinstance(s, URIRef) and isinstance(o, URIRef):
            A = type_map[str(s)]; B = type_map[str(o)]
            rel = qname(str(p))
            class_edges.add((A, B, rel))

    net = Network(height="600px", width="100%", directed=True, notebook=False, bgcolor="#ffffff")
    net.set_options("""
    {
      "nodes": {"shape": "ellipse", "font": {"face": "Segoe UI", "size": 16}, "borderWidth": 1},
      "edges": {
        "arrows": {"to": {"enabled": true, "scaleFactor": 0.8}},
        "font": {"size": 12, "face": "Segoe UI", "align": "middle"},
        "smooth": {"enabled": true, "type": "dynamic"}
      },
      "physics": {"stabilization": {"enabled": true}}
    }
    """)

    classes = sorted({c for A,B,_ in class_edges for c in (A,B)})
    for c in classes:
        net.add_node(c, label=c, color=COLOR_MAP.get(c.rsplit(":",1)[-1], "#e5e5e5"), shape="ellipse")
    for A,B,rel in class_edges:
        net.add_edge(A, B, label=rel)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    net.write_html(out_path)

    if overlay_text:
        _inject_overlay(out_path, overlay_text)

def _inject_overlay(html_path: str, text: str) -> None:
    try:
        with open(html_path, "r", encoding="utf-8") as f:
            content = f.read()
        box = (
            "\n<div id=\"rdf-meta\" style=\"position: fixed; top: 10px; right: 10px; z-index: 9;" \
            "background: rgba(255,255,255,0.96); border: 1px solid #ddd; border-radius: 8px;" \
            "padding: 8px 10px; font: 13px/1.3 Segoe UI, Arial, sans-serif; white-space: pre-wrap;" \
            "max-width: 40vw; box-shadow: 0 1px 4px rgba(0,0,0,.08);\">" \
            + html.escape(text) + "</div>\n" \
            + "<script>window.addEventListener('load',function(){try{if(window.network){network.once('stabilizationIterationsDone',function(){network.setOptions({physics:false});try{network.stopSimulation();}catch(e){}});}}catch(e){}});</script>\n"
        )
        content = content.replace("</body>", box + "</body>")
        with open(html_path, "w", encoding="utf-8") as f:
            f.write(content)
    except Exception:
        # best-effort: ignore if injection fails
        pass

def _extract_xml_meta(xml_path: str) -> tuple[str, list[tuple[str,str]]]:
    base = ""
    pairs: list[tuple[str, str]] = []
    try:
        with open(xml_path, "r", encoding="utf-8") as f:
            head = f.read(4096)
        m = re.search(r"xml:base\s*=\s*\"([^\"]+)\"", head)
        base = m.group(1) if m else ""
        for m2 in re.finditer(r"xmlns:([A-Za-z_][\w.-]*)\s*=\s*\"([^\"]+)\"", head):
            pairs.append((m2.group(1), m2.group(2)))
    except Exception:
        pass
    return base, pairs

def basic_checks(g: Graph) -> list[str]:
    issues = []
    if not any(True for _ in g.triples((None, RDF.type, URIRef(VOC + "Run")))):
        issues.append("No voc:Run found. Fill RUN_SLUG in data.xml.")
    if not any(True for _ in g.triples((None, RDF.type, URIRef(VOC + "Measurement")))):
        issues.append("No voc:Measurement found. Keep meas-lat and meas-lap.")
    for m, _, _ in g.triples((None, RDF.type, URIRef(VOC + "Measurement"))):
        has_val  = any(True for _ in g.triples((m, URIRef(VOC + "value"), None)))
        has_unit = any(True for _ in g.triples((m, URIRef(VOC + "unit"),  None)))
        if not has_val or not has_unit:
            issues.append(f"{m} missing value and/or unit.")
    return issues

def measurement_table(g: Graph) -> str:
    lines = []
    for m, _, _ in g.triples((None, RDF.type, URIRef(VOC + "Measurement"))):
        code = next((str(o) for _,_,o in g.triples((m, URIRef(VOC + "ofType"), None))), "")
        val  = next((str(o) for _,_,o in g.triples((m, URIRef(VOC + "value"), None))), "")
        unit = next((str(o) for _,_,o in g.triples((m, URIRef(VOC + "unit"), None))), "")
        sens = next((str(o) for _,_,o in g.triples((m, URIRef(VOC + "observedBy"), None))), "—")
        mid  = m.rsplit("#",1)[-1] if "#" in str(m) else m.rsplit("/",1)[-1]
        code_l = code.rsplit("#",1)[-1] if "#" in code else code.rsplit("/",1)[-1]
        sens_l = (sens.rsplit("#",1)[-1] if isinstance(sens,str) and "#" in sens
                  else (sens.rsplit("/",1)[-1] if isinstance(sens,str) else "—"))
        lines.append(f"{mid:<14} · {code_l:<28} · {val:<8} · {unit:<6} · {sens_l}")
    return "\n".join(lines) if lines else "(no measurements found)"

@app.route("/", methods=["GET"])
def index():
    # 1) ensure data.xml exists
    if not os.path.exists(DATA_PATH):
        return render_template("index.html",
                               errors=[f"Missing data.xml at: {DATA_PATH}"],
                               triple_count=0,
                               table_measurements="(n/a)",
                               cache=os.urandom(4).hex())

    # 2) parse
    g = Graph()
    try:
        g.parse(DATA_PATH, format="xml")
    except Exception as e:
        return render_template("index.html",
                               errors=[f"Parse error in data.xml: {html.escape(str(e))}"],
                               triple_count=0,
                               table_measurements="(n/a)",
                               cache=os.urandom(4).hex())

    # 3) checks + graphs
    errors = basic_checks(g)
    os.makedirs(STATIC_DIR, exist_ok=True)

    # Build overlay text with xml:base and xmlns declarations
    xml_base, ns_pairs = _extract_xml_meta(DATA_PATH)
    overlay_lines = []
    if xml_base:
        overlay_lines.append(f"xml:base = {xml_base}")
    for p, ns in ns_pairs:
        overlay_lines.append(f"xmlns:{p} = {ns}")
    overlay = "\n".join(overlay_lines) if overlay_lines else None

    build_instance_html(g, os.path.join(STATIC_DIR, "graph_instance.html"), overlay)
    build_class_html(g,    os.path.join(STATIC_DIR, "graph_class.html"), overlay)

    return render_template("index.html",
                           errors=errors,
                           triple_count=len(g),
                           table_measurements=measurement_table(g),
                           cache=os.urandom(4).hex())

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000, debug=True)
