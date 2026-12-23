# HC-AI | ticket: FDD-TOOL-CODEMAP
"""Tests for ``codebase-map diff <ref>`` and ``generate --diff <ref>``.

Every test edits files in a real, temporary git repository. The command used
to look at ``.py`` files only, so an edited ``.ts`` or ``.html`` file gave "No
changed Python files found" although the graph had its functions.
"""

from __future__ import annotations

import json
import os
import subprocess
import unicodedata
from pathlib import Path

import pytest

from codebase_map.cli import main
from codebase_map.config import Config, SourceConfig
from codebase_map.graph.builder import GraphBuilder
from codebase_map.graph.diff import DiffAnalyzer, DiffResult
from codebase_map.graph.models import Graph

NOTHING = "[OK] No changed source files found for: HEAD\n"

needs_html = pytest.mark.skipif(
    "html" not in GraphBuilder.PARSERS, reason="needs the HTML parser (PR #176)"
)

PY_SERVICE = "def price(n):\n    return n * 2\n"
PY_ROUTER = "from service import price\n\n\ndef checkout():\n    return price(3)\n"
TS_CART = "export function total(n: number) {\n  return n * 2;\n}\n"
TS_PAGE = (
    'import { total } from "./cart";\n\n'
    "export function showCart() {\n  return total(3);\n}\n"
)
HTML_PAGE = (
    "<!doctype html>\n<title>Shop</title>\n<script>\n"
    "function total(n) {\n  return n * 2;\n}\n"
    "function showCart() {\n  return total(3);\n}\n"
    "</script>\n"
)


class Repo:
    """A git repository with one commit, and the graph made from it."""

    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self.git("init", "-q")

    def git(self, *args: str) -> str:
        identity = ("-c", "user.name=t", "-c", "user.email=t@example.com")
        done = subprocess.run(
            ["git", *identity, *args],
            cwd=self.root,
            check=True,
            capture_output=True,
            encoding="utf-8",
        )
        return done.stdout.strip()

    def write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def edit(self, rel: str) -> None:
        """Change a number, so the file keeps its functions."""
        path = self.root / rel
        before = path.read_text(encoding="utf-8")
        path.write_text(before.replace("2", "5"), encoding="utf-8")
        assert path.read_text(encoding="utf-8") != before

    def commit(self) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")
        return self.git("rev-parse", "HEAD")

    def graph(self, *languages: str, folder: str = "") -> Graph:
        config = Config(
            project="shop",
            sources=[SourceConfig(path=".", language=lang) for lang in languages],
            project_root=self.root / folder,
        )
        return GraphBuilder(config, use_cache=False).build()

    def diff(self, graph: Graph, ref: str = "HEAD", folder: str = "") -> DiffResult:
        return DiffAnalyzer(graph, project_root=self.root / folder).analyze(ref)


@pytest.fixture()
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Repo:
    # The developer's own git settings must not change the result
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "no-gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    return Repo(tmp_path / "shop")


def _names(result: DiffResult) -> list[str]:
    return [node.name for node in result.changed_nodes]


def _impacted(result: DiffResult) -> list[str]:
    return [node.name for node in result.impacted_nodes]


class TestPython:
    """A project with only Python."""

    @pytest.fixture()
    def project(self, repo: Repo) -> Repo:
        repo.write("service.py", PY_SERVICE)
        repo.write("router.py", PY_ROUTER)
        repo.write("README.md", "2 files\n")
        repo.write("docs/index.html", HTML_PAGE)
        repo.write("static/app.js", "function menu() {\n  return 2;\n}\n")
        repo.commit()
        return repo

    def test_edited_file(self, project: Repo) -> None:
        graph = project.graph("python")
        project.edit("service.py")

        result = project.diff(graph)

        assert result.changed_files == ["service.py"]
        assert _names(result) == ["price"]
        assert _impacted(result) == ["checkout"]

    def test_files_of_other_languages_are_not_listed(self, project: Repo) -> None:
        graph = project.graph("python")
        for rel in ("service.py", "README.md", "docs/index.html", "static/app.js"):
            project.edit(rel)

        assert project.diff(graph).changed_files == ["service.py"]

    def test_file_names_that_end_alike(self, repo: Repo) -> None:
        for name in ("utils", "my_utils"):
            repo.write(f"{name}.py", f"def {name}_total(n):\n    return n * 2\n")
        repo.commit()
        graph = repo.graph("python")

        repo.edit("my_utils.py")
        assert _names(repo.diff(graph)) == ["my_utils_total"]

        repo.git("checkout", "my_utils.py")
        repo.edit("utils.py")
        assert _names(repo.diff(graph)) == ["utils_total"]

    def test_folders_with_the_same_name(self, repo: Repo) -> None:
        for app in ("orders", "billing"):
            code = f"def {app}_total(n):\n    return n * 2\n"
            repo.write(f"{app}/core/utils.py", code)
        repo.write("core/utils.py", "def core_total(n):\n    return n * 2\n")
        repo.commit()
        graph = repo.graph("python")
        repo.edit("orders/core/utils.py")

        assert _names(repo.diff(graph)) == ["orders_total"]

    def test_graph_with_a_path_prefix_that_is_nowhere(self, project: Repo) -> None:
        graph = project.graph("python")
        for node in graph.nodes.values():
            node.file_path = f"checkout-copy/{node.file_path}"
        del graph.metadata["files"]
        project.edit("service.py")

        assert _names(project.diff(graph)) == ["price"]


class TestTypeScript:
    @pytest.fixture()
    def project(self, repo: Repo) -> Repo:
        repo.write("src/cart.ts", TS_CART)
        repo.write("src/page.tsx", TS_PAGE)
        repo.write("README.md", "2 files\n")
        repo.commit()
        return repo

    def test_edited_file(self, project: Repo) -> None:
        graph = project.graph("typescript")
        project.edit("src/cart.ts")

        result = project.diff(graph)

        assert result.changed_files == ["src/cart.ts"]
        assert _names(result) == ["total"]
        assert _impacted(result) == ["showCart"]

    def test_file_added_after_the_graph_was_made(self, project: Repo) -> None:
        graph = project.graph("typescript")
        project.write("src/menu.jsx", "export function menu() {\n  return 1;\n}\n")
        project.git("add", "-A")

        result = project.diff(graph)

        assert result.changed_files == ["src/menu.jsx"]
        assert result.changed_nodes == []

    def test_renamed_file_is_listed_under_its_new_name(self, project: Repo) -> None:
        project.git("mv", "src/cart.ts", "src/basket.ts")
        graph = project.graph("typescript")

        result = project.diff(graph)

        assert result.changed_files == ["src/basket.ts"]
        assert _names(result) == ["total"]

    def test_deleted_file_is_not_listed(self, project: Repo) -> None:
        graph = project.graph("typescript")
        (project.root / "src/cart.ts").unlink()
        assert project.diff(graph).changed_files == []

        (project.root / "src/page.tsx").write_text(
            TS_PAGE.replace("3", "4"), encoding="utf-8"
        )
        result = project.diff(graph)
        assert result.changed_files == ["src/page.tsx"]
        assert _names(result) == ["showCart"]

    def test_commit_range(self, project: Repo) -> None:
        first = project.git("rev-parse", "HEAD")
        project.edit("src/cart.ts")
        second = project.commit()

        result = project.diff(project.graph("typescript"), f"{first}..{second}")

        assert result.changed_files == ["src/cart.ts"]
        assert _names(result) == ["total"]

    def test_graph_without_the_list_of_files(self, project: Repo) -> None:
        """Graphs written before VIBE-102 have no ``metadata.files``."""
        graph = project.graph("typescript")
        del graph.metadata["files"]
        project.edit("src/cart.ts")

        assert _names(project.diff(graph)) == ["total"]


class TestSamePathEnding:
    """index.ts and page.tsx exist in many folders; only one was edited."""

    @pytest.fixture()
    def project(self, repo: Repo) -> Repo:
        for app in ("web", "admin"):
            repo.write(f"{app}/src/index.ts", TS_CART.replace("total", f"{app}Total"))
        repo.write("index.ts", TS_CART.replace("total", "rootTotal"))
        repo.commit()
        return repo

    def test_only_the_edited_file_is_reported(self, project: Repo) -> None:
        graph = project.graph("typescript")
        project.edit("web/src/index.ts")
        assert _names(project.diff(graph)) == ["webTotal"]

    def test_project_in_a_folder_of_the_repository(self, project: Repo) -> None:
        graph = project.graph("typescript", folder="web")
        project.edit("web/src/index.ts")
        project.edit("admin/src/index.ts")

        # Git lists the whole repository; the map has the files of web/ only
        result = project.diff(graph, folder="web")
        assert result.changed_files == ["admin/src/index.ts", "web/src/index.ts"]
        assert _names(result) == ["webTotal"]

        project.git("checkout", "web")
        assert _names(project.diff(graph, folder="web")) == []

    def test_project_in_a_folder_with_diff_relative(self, project: Repo) -> None:
        """A setting some developers have; git then shortens the names."""
        project.git("config", "diff.relative", "true")
        graph = project.graph("typescript", folder="web")
        project.edit("web/src/index.ts")
        project.edit("index.ts")

        assert _names(project.diff(graph, folder="web")) == ["webTotal"]


class TestRunFromAnotherFolder:
    """``diff -f <graph>`` where the graph belongs to another folder."""

    @pytest.fixture()
    def project(self, repo: Repo, monkeypatch: pytest.MonkeyPatch) -> Repo:
        for app in ("web", "admin"):
            repo.write(f"{app}/src/index.ts", TS_CART.replace("total", f"{app}Total"))
        # The same name at the top and in web/, as each has its own settings
        repo.write("eslint.config.js", "export function rules() {\n  return 2;\n}\n")
        repo.write("web/eslint.config.js", "export function rules() {}\n")
        repo.write(".gitignore", "docs/\n.codebase-map-cache*\n")
        repo.commit()
        monkeypatch.chdir(repo.root / "web")
        assert main(["generate"]) == 0
        return repo

    @staticmethod
    def changed(capsys: pytest.CaptureFixture[str], graph: str) -> list[str]:
        capsys.readouterr()
        assert main(["diff", "HEAD", "--json", "-f", graph]) == 0
        return [n["name"] for n in json.loads(capsys.readouterr().out)["changed_nodes"]]

    @pytest.mark.parametrize(
        ("folder", "graph"),
        [
            (".", "web/docs/function-map/graph.json"),
            ("web", "docs/function-map/graph.json"),
            ("web/docs/function-map", "graph.json"),
        ],
    )
    def test_only_files_of_the_graph(
        self,
        project: Repo,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        folder: str,
        graph: str,
    ) -> None:
        monkeypatch.chdir(project.root / folder)
        project.edit("admin/src/index.ts")
        project.edit("eslint.config.js")
        assert self.changed(capsys, graph) == []

        project.edit("web/src/index.ts")
        assert self.changed(capsys, graph) == ["webTotal"]

    @pytest.mark.parametrize("folder", [".", "web"])
    def test_every_file_exists_in_both_folders(
        self,
        repo: Repo,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        folder: str,
    ) -> None:
        repo.write("index.ts", TS_CART.replace("total", "rootTotal"))
        repo.write("web/index.ts", TS_CART.replace("total", "webTotal"))
        repo.write(".gitignore", "docs/\n.codebase-map-cache*\n")
        repo.commit()
        monkeypatch.chdir(repo.root / "web")
        assert main(["generate"]) == 0
        web = repo.root / "web"
        saved = next((web / ".codebase-map-cache" / "snapshots").glob("*.json"))
        graphs = [web / "docs" / "function-map" / "graph.json", saved]
        monkeypatch.chdir(repo.root / folder)

        repo.edit("index.ts")
        assert [self.changed(capsys, str(g)) for g in graphs] == [[], []]
        repo.edit("web/index.ts")
        assert [self.changed(capsys, str(g)) for g in graphs] == [["webTotal"]] * 2

    @pytest.mark.parametrize("suffix", ["py", "ts"])
    def test_file_deleted_from_a_folder_like_the_one_above(
        self,
        repo: Repo,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        suffix: str,
    ) -> None:
        """The folder above then has more of the graph's files than web/."""
        code = {"py": "def NAME(n):\n    return n * 2\n", "ts": TS_CART}[suffix]
        for folder in ("", "web/"):
            for name in ("main", "utils", "extra"):
                function = f"{folder.strip('/')}_{name}"
                text = code.replace("NAME", function).replace("total", function)
                repo.write(f"{folder}{name}.{suffix}", text)
        repo.write(".gitignore", "docs/\n.codebase-map-cache*\n")
        repo.commit()
        monkeypatch.chdir(repo.root / "web")
        assert main(["generate"]) == 0
        (repo.root / "web" / f"extra.{suffix}").unlink()
        repo.edit(f"web/main.{suffix}")

        assert self.changed(capsys, "docs/function-map/graph.json") == ["web_main"]

    def test_config_above_several_repositories(
        self,
        tmp_path: Path,
        repo: Repo,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """The graph names files from a folder that is not in the repository."""
        other = Repo(tmp_path / "admin")
        for project, name in ((repo, "shop"), (other, "admin")):
            code = f"def {name}_total(n):\n    return n * 2\n"
            project.write("core/utils.py", code)
            project.commit()
        monkeypatch.chdir(tmp_path)
        assert main(["generate"]) == 0
        repo.edit("core/utils.py")
        monkeypatch.chdir(repo.root)

        graph = tmp_path / "docs" / "function-map" / "graph.json"
        assert self.changed(capsys, str(graph)) == ["shop_total"]

        # In a worktree the folder has another name than in the graph. The
        # same path in the other repository cannot be told apart then.
        repo.git("worktree", "add", "-q", "../shop-fix")
        fix = tmp_path / "shop-fix"
        monkeypatch.chdir(fix)
        (fix / "core" / "utils.py").write_text("x = 1\n", encoding="utf-8")
        assert "shop_total" in self.changed(capsys, str(graph))

    def test_repository_inside_the_one_of_the_graph(self, repo: Repo) -> None:
        """Both have a setup.py, so the recorded folder seems to fit a little."""
        inner = Repo(repo.root / "shop")
        for rel in ("setup.py", "core/utils.py", "core/api.py"):
            name = Path(rel).stem
            inner.write(rel, f"def {name}(n):\n    return n * 2\n")
        inner.commit()
        repo.write("setup.py", "def outer():\n    return 2\n")
        repo.commit()
        graph = repo.graph("python")
        inner.edit("core/utils.py")

        place = repo.root / "docs" / "function-map" / "graph.json"
        analyzer = DiffAnalyzer(graph, project_root=inner.root, graph_path=place)
        assert _names(analyzer.analyze("HEAD")) == ["utils"]

    def test_graph_file_moved_out_of_the_repository(
        self,
        tmp_path: Path,
        repo: Repo,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Two folders alike; the graph itself says which one it is of."""
        for app in ("admin", "web"):
            for name in ("models", "orders"):
                code = f"def {app}_{name}(n):\n    return n * 2\n"
                repo.write(f"{app}/{name}.py", code)
        repo.commit()
        saved = tmp_path / "graph.json"
        data = repo.graph("python", folder="web").to_dict()
        saved.write_text(json.dumps(data), encoding="utf-8")
        monkeypatch.chdir(repo.root)
        repo.edit("admin/models.py")
        repo.edit("web/orders.py")
        assert self.changed(capsys, str(saved)) == ["web_orders"]

        # A graph made before that was recorded: nothing is left out
        del data["metadata"]["project_dir"]
        saved.write_text(json.dumps(data), encoding="utf-8")
        assert "web_orders" in self.changed(capsys, str(saved))

    def test_graph_of_another_worktree(
        self,
        tmp_path: Path,
        repo: Repo,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A worktree inside the main checkout, with the graph of the latter."""
        repo.write("core/utils.py", PY_SERVICE)
        settings = "sources:\n  - path: core\n    language: python\n"
        repo.write("codebase-map.yaml", settings)
        repo.write(".gitignore", "docs/\n.codebase-map-cache*\ntrees/\n")
        repo.commit()
        monkeypatch.chdir(repo.root)
        assert main(["generate"]) == 0
        repo.git("worktree", "add", "-q", "trees/fix")
        monkeypatch.chdir(repo.root / "trees" / "fix")
        repo.edit("trees/fix/core/utils.py")

        graph = str(repo.root / "docs" / "function-map" / "graph.json")
        assert self.changed(capsys, graph) == ["price"]


class TestSourceOutsideTheProjectFolder:
    def test_parent_folder(self, repo: Repo) -> None:
        repo.write("shared/cart.ts", TS_CART)
        repo.write("web/page.ts", TS_PAGE)
        repo.commit()
        config = Config(
            project="shop",
            sources=[SourceConfig(path="../shared", language="typescript")],
            project_root=repo.root / "web",
        )
        graph = GraphBuilder(config, use_cache=False).build()
        repo.edit("shared/cart.ts")

        assert _names(repo.diff(graph, folder="web")) == ["total"]

    def test_symbolic_link(self, repo: Repo) -> None:
        repo.write("packages/app/cart.ts", TS_CART)
        try:
            os.symlink("packages/app", repo.root / "src", target_is_directory=True)
        except OSError:
            pytest.skip("symbolic links are not allowed here")
        repo.commit()
        config = Config(
            project="shop",
            sources=[SourceConfig(path="src", language="typescript")],
            project_root=repo.root,
        )
        graph = GraphBuilder(config, use_cache=False).build()
        repo.edit("packages/app/cart.ts")

        assert _names(repo.diff(graph)) == ["total"]

    def test_link_that_points_to_another_file(self, repo: Repo) -> None:
        repo.write("one.ts", TS_CART.replace("total", "one"))
        repo.write("two.ts", TS_CART.replace("total", "two"))
        link = repo.root / "current.ts"
        try:
            os.symlink("one.ts", link)
        except OSError:
            pytest.skip("symbolic links are not allowed here")
        repo.commit()
        link.unlink()
        os.symlink("two.ts", link)
        graph = repo.graph("typescript")

        result = repo.diff(graph)

        assert result.changed_files == ["current.ts"]
        assert [n.file_path for n in result.changed_nodes] == ["current.ts"]


@pytest.mark.parametrize("form", ["NFC", "NFD"])
def test_vietnamese_file_name(repo: Repo, form: str) -> None:
    """Git escapes such names by default, and macOS may store them as NFD."""
    rel = unicodedata.normalize(form, "trang/bán hàng.ts")
    repo.write(rel, TS_CART)
    repo.commit()
    graph = repo.graph("typescript")
    repo.edit(rel)

    result = repo.diff(graph)

    listed = [unicodedata.normalize("NFC", f) for f in result.changed_files]
    assert listed == ["trang/bán hàng.ts"]
    assert _names(result) == ["total"]


def test_python_and_typescript_together(repo: Repo) -> None:
    repo.write("api/service.py", PY_SERVICE)
    repo.write("web/cart.ts", TS_CART)
    repo.commit()
    graph = repo.graph("python", "typescript")
    repo.edit("api/service.py")
    repo.edit("web/cart.ts")

    result = repo.diff(graph)

    assert result.changed_files == ["api/service.py", "web/cart.ts"]
    assert _names(result) == ["price", "total"]


@needs_html
class TestHtml:
    @pytest.fixture()
    def project(self, repo: Repo) -> Repo:
        repo.write("index.html", HTML_PAGE)
        repo.write("help/index.html", HTML_PAGE.replace("total", "helpTotal"))
        repo.commit()
        return repo

    def test_edited_page(self, project: Repo) -> None:
        graph = project.graph("html")
        project.edit("index.html")

        result = project.diff(graph)

        assert result.changed_files == ["index.html"]
        assert _names(result) == ["total", "showCart"]
        assert {n.file_path for n in result.changed_nodes} == {"index.html"}

    def test_page_with_the_same_name_in_a_folder(self, project: Repo) -> None:
        graph = project.graph("html")
        project.edit("help/index.html")

        result = project.diff(graph)

        assert {n.file_path for n in result.changed_nodes} == {"help/index.html"}

    def test_page_without_functions(self, repo: Repo) -> None:
        repo.write("index.html", "<title>2 products</title>\n")
        repo.commit()
        graph = repo.graph("html")
        repo.edit("index.html")

        assert repo.diff(graph).changed_files == ["index.html"]

    def test_the_map_itself_is_not_listed(
        self,
        repo: Repo,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A committed map changes with every ``generate``."""
        repo.write("index.html", HTML_PAGE)
        monkeypatch.chdir(repo.root)
        assert main(["generate"]) == 0
        repo.commit()
        repo.edit("index.html")
        assert main(["generate", "--diff", "HEAD"]) == 0
        assert "docs/function-map/index.html" in repo.git("diff", "--name-only")

        baked = repo.root / "docs" / "function-map" / "pr_diff.json"
        data = json.loads(baked.read_text(encoding="utf-8"))
        assert data["changed_files"] == ["index.html"]
        capsys.readouterr()
        assert main(["diff", "HEAD"]) == 0
        assert "Changed Files (1):\n  M index.html\n" in capsys.readouterr().out

    def test_page_next_to_the_graph_file(
        self,
        project: Repo,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """The map is told by its content, not by being beside graph.json."""
        settings = {
            "sources": [{"path": ".", "language": "html"}],
            "output": {"dir": ".", "formats": ["json"]},
        }
        project.write("codebase-map.json", json.dumps(settings))
        monkeypatch.chdir(project.root)
        project.edit("index.html")
        assert main(["generate", "--diff", "HEAD"]) == 0
        capsys.readouterr()

        assert main(["diff", "HEAD", "-f", "graph.json"]) == 0

        out = capsys.readouterr().out
        assert "Changed Files (1):\n  M index.html\n" in out
        assert "Changed Nodes (2):\n  * total " in out
        baked = json.loads((project.root / "pr_diff.json").read_text(encoding="utf-8"))
        assert baked["changed_files"] == ["index.html"]


class TestCommandLine:
    """The commands as typed, without a config file."""

    @pytest.fixture()
    def project(self, repo: Repo, monkeypatch: pytest.MonkeyPatch) -> Repo:
        repo.write("src/cart.ts", TS_CART)
        repo.write("src/page.tsx", TS_PAGE)
        repo.write("README.md", "2 files\n")
        repo.write(".gitignore", "docs/\n.codebase-map-cache*\n")
        repo.commit()
        monkeypatch.chdir(repo.root)
        assert main(["generate"]) == 0
        return repo

    def test_diff_text(self, project: Repo, capsys: pytest.CaptureFixture[str]) -> None:
        project.edit("src/cart.ts")
        capsys.readouterr()

        assert main(["diff", "HEAD"]) == 0

        out = capsys.readouterr().out
        assert "Changed Files (1):\n  M src/cart.ts\n" in out
        assert "Changed Nodes (1):\n  * total " in out
        assert "Impact Zone (1 affected nodes):\n  !! showCart " in out

    def test_diff_without_source_changes(
        self, project: Repo, capsys: pytest.CaptureFixture[str]
    ) -> None:
        project.edit("README.md")
        capsys.readouterr()

        assert main(["diff", "HEAD"]) == 0

        assert capsys.readouterr().out == NOTHING

    def test_generate_puts_the_change_in_the_pr_diff_view(self, project: Repo) -> None:
        project.edit("src/cart.ts")

        assert main(["generate", "--diff", "HEAD"]) == 0

        output = project.root / "docs" / "function-map"
        data = json.loads((output / "pr_diff.json").read_text(encoding="utf-8"))
        assert data["changed_files"] == ["src/cart.ts"]
        assert [n["name"] for n in data["changed_nodes"]] == ["total"]
        page = (output / "index.html").read_text(encoding="utf-8")
        assert '"changed_files": ["src/cart.ts"]' in page
