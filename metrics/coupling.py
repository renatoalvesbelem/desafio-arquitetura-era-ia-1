"""Mede o acoplamento dos módulos de app/helpdesk e desenha o gráfico A x I.

Uso:
    python metrics/coupling.py <caminho para app/helpdesk> <nome>

Grava metrics/results/<nome>.csv e metrics/results/<nome>.png.

Régua (a do enunciado, não mexer):
  - componente = cada .py da pasta, com subpastas, menos os __init__.py
  - dependência = import que resolve para outro componente
  - Ca = quantos importam o componente, Ce = quantos ele importa
  - I = Ce / (Ce + Ca), 0 se os dois forem zero
  - A = classes abstratas (Protocol ou ABC) / total de classes, 0 se não houver classe
  - D = |A + I - 1|
"""

import ast
import csv
import sys
from pathlib import Path

ABSTRACT_BASES = {"Protocol", "ABC"}
RESULTS = Path(__file__).parent / "results"


def find_components(root: Path) -> dict[str, Path]:
    components = {}
    for path in sorted(root.rglob("*.py")):
        if path.name == "__init__.py":
            continue
        name = ".".join(path.relative_to(root).with_suffix("").parts)
        components[name] = path
    return components


def resolve(candidate: str, components: dict[str, Path]) -> str | None:
    """Devolve o componente que `candidate` nomeia, ou None se não for um."""
    return candidate if candidate in components else None


def imports_of(name: str, path: Path, components: dict[str, Path], package: str) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    # pacote onde o módulo mora, relativo à raiz medida: "adapters.gateway" -> ["adapters"]
    here = name.split(".")[:-1]
    found = set()

    def add(dotted: str, names: list[str]):
        # "from x import y": y pode ser um módulo (x.y) ou um símbolo de x
        hit = False
        for imported in names:
            target = resolve(f"{dotted}.{imported}" if dotted else imported, components)
            if target:
                found.add(target)
                hit = True
        if not hit or resolve(dotted, components):
            target = resolve(dotted, components)
            if target:
                found.add(target)

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names = [alias.name for alias in node.names]
            if node.level:  # relativo
                base = here[: len(here) - (node.level - 1)] if node.level > 1 else here
                if node.level - 1 > len(here):
                    continue  # sai da pasta medida
                dotted = ".".join(base + (node.module.split(".") if node.module else []))
                add(dotted, names)
            elif node.module and (node.module == package or node.module.startswith(package + ".")):
                add(node.module[len(package):].lstrip("."), names)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith(package + "."):
                    target = resolve(alias.name[len(package) + 1:], components)
                    if target:
                        found.add(target)

    found.discard(name)
    return found


def abstractness(path: Path) -> float:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    classes = [node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)]
    if not classes:
        return 0.0

    def base_name(base: ast.expr) -> str:
        if isinstance(base, ast.Subscript):  # Protocol[T]
            base = base.value
        if isinstance(base, ast.Attribute):  # typing.Protocol, abc.ABC
            return base.attr
        return getattr(base, "id", "")

    abstract = [c for c in classes if any(base_name(b) in ABSTRACT_BASES for b in c.bases)]
    return len(abstract) / len(classes)


def measure(root: Path) -> list[dict]:
    components = find_components(root)
    package = root.name
    efferent = {name: imports_of(name, path, components, package) for name, path in components.items()}

    rows = []
    for name, path in components.items():
        ce = len(efferent[name])
        ca = sum(1 for other, deps in efferent.items() if name in deps)
        i = ce / (ce + ca) if ce + ca else 0.0
        a = abstractness(path)
        rows.append({"component": name, "ca": ca, "ce": ce, "i": round(i, 2), "a": round(a, 2),
                     "d": round(abs(a + i - 1), 2)})
    return rows


def write_csv(rows: list[dict], target: Path):
    with target.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=["component", "ca", "ce", "i", "a", "d"])
        writer.writeheader()
        writer.writerows(rows)


def plot(rows: list[dict], title: str, target: Path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(7.5, 7.5))
    ax.fill([0, 0.5, 0.5, 0], [0, 0, 0.5, 0.5], color="#d9534f", alpha=0.10, linewidth=0)
    ax.fill([0.5, 1, 1, 0.5], [0.5, 0.5, 1, 1], color="#f0ad4e", alpha=0.10, linewidth=0)
    ax.text(0.25, 0.42, "zona de dor", color="#a94442", fontsize=9, ha="center")
    ax.text(0.75, 0.92, "zona de inutilidade", color="#8a6d3b", fontsize=9, ha="center")
    ax.plot([0, 1], [1, 0], color="#444", linewidth=1.2, linestyle="--", label="Main Sequence (A + I = 1)")

    # componentes que caem no mesmo ponto dividem um rótulo só
    points: dict[tuple[float, float], list[str]] = {}
    for row in rows:
        points.setdefault((row["i"], row["a"]), []).append(row["component"])
    for (i, a), names in points.items():
        ax.scatter([i], [a], s=60, color="#1f77b4", zorder=3)
        # um nome por linha, empilhado acima do ponto; na borda direita o texto vai para a esquerda
        right = i > 0.9
        ax.annotate("\n".join(names), (i, a), textcoords="offset points",
                    xytext=(-7 if right else 7, 7), ha="right" if right else "left", fontsize=8)

    ax.set_xlim(-0.05, 1.05)
    ax.set_ylim(-0.05, 1.05)
    ax.set_xlabel("I (instabilidade)")
    ax.set_ylabel("A (abstração)")
    ax.set_title(f"A x I — {title}")
    ax.set_aspect("equal")
    ax.grid(alpha=0.25)
    ax.legend(loc="upper center", fontsize=8)
    fig.tight_layout()
    fig.savefig(target, dpi=130)


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    root, name = Path(sys.argv[1]).resolve(), sys.argv[2]
    if not root.is_dir():
        sys.exit(f"pasta não encontrada: {root}")

    rows = measure(root)
    RESULTS.mkdir(parents=True, exist_ok=True)
    write_csv(rows, RESULTS / f"{name}.csv")
    plot(rows, name, RESULTS / f"{name}.png")

    print(f"{'component':<28}{'ca':>4}{'ce':>4}{'i':>6}{'a':>6}{'d':>6}")
    for row in rows:
        print(f"{row['component']:<28}{row['ca']:>4}{row['ce']:>4}{row['i']:>6}{row['a']:>6}{row['d']:>6}")


if __name__ == "__main__":
    main()
