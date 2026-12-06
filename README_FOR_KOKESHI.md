# README for kokeshi — `.env` で設定して一発実行する手順

[README.md](README.md) の Quick start と同じく **01a → 01b → 01e → 02c → 03 → 04** の全フェーズを実行します。違いは次の2点です。

- 設定（使うモデル、API キー、対象リポジトリの場所など）を **`.env` ファイル1つ** にまとめる
- **`bash scripts/run_kokeshi.sh` の1コマンド** で全フェーズを順番に実行する

```text
01a 仕様収集 ─ 01b 仕様の図式化      ← 常に claude で実行（MCP とスキルが必要なため）
01e プロパティ生成 ─ 02c コード対応づけ ─ 03 監査 ─ 04 誤検知フィルタ
                                      ← .env の ORCHESTRATOR_RUNNER で実行（codex など）
```

社内の設計書・要件定義書を使って監査する場合は、まず次の「通しの手順」を見てください。各手順の詳細は、後ろの節 1〜8 にあります。

---

## 社内設計書で監査する：通しの手順

社内システムにある設計書・要件定義書（Markdown）をスキル `/internal-spec-fetch` で取得し、その保存先を SPECA に指定して、監査結果が出るまでの流れです。

```text
社内システム ──(MCP)──▶ /internal-spec-fetch ──▶ internal_specs/   ← 取得先
                                                    │  .env の SPECA_LOCAL_SPEC_DIR で指定
                                                    ▼
                           bash scripts/run_kokeshi.sh ──▶ outputs/04_PARTIAL_*.json
```

### 手順 1. セットアップ（最初の1回だけ）
[2. セットアップ](#2-セットアップ最初の1回だけ) の手順をすべて済ませます。

### 手順 2. 社内システムの MCP サーバーを Claude Code に接続する（最初の1回だけ）
設計書がある社内システム（Confluence、Notion、Google Drive、ファイルサーバなど）の MCP サーバーを登録します。コマンドの中身は MCP サーバーごとに違うので、そのサーバーの説明に従ってください。

```bash
claude mcp add <サーバー名> -- <起動コマンド>    # 例。実際の書き方はサーバーの説明を参照
claude mcp list                                  # 登録されて接続できているか確認
```

> この MCP サーバーを使うのは手順 5 のスキル実行時だけで、SPECA のパイプライン（01a〜04）からは使いません。`scripts/setup_mcp.sh` に追加する必要はありません。

### 手順 3. 監査対象のコードの情報を用意する
`outputs/TARGET_INFO.json`（監査するリポジトリとコミット）と `outputs/BUG_BOUNTY_SCOPE.json`（監査範囲と重大度）を作ります。書き方は [3. 監査対象の設定ファイルを用意する](#3-監査対象の設定ファイルを用意する) を見てください。

### 手順 4. `.env` を作り、取得先のフォルダを決める

```bash
cp .env.example .env
```

`.env` に、ランタイムの設定（[4. `.env` を作る](#4-env-を作る)）と、**設計書の取得先フォルダ**を書きます。

```bash
ORCHESTRATOR_RUNNER=codex
OPENAI_API_KEY=sk-...
OPENAI_MODEL=gpt-6.1-sol
SPECA_API_REASONING_EFFORT=medium
SPECA_02C_RESOLUTION=graph
SPECA_TARGET_WORKSPACE=target_workspace

# 設計書の取得先（＝ SPECA が読む場所）
SPECA_LOCAL_SPEC_DIR=internal_specs
```

- スキルはこの `SPECA_LOCAL_SPEC_DIR` を読んで保存先を決めます。**スキルを実行する前に設定**しておくと、取得先と SPECA が読む場所が必ず一致します。省略すると `internal_specs` になり、スキルが `.env` に追記します。
- `internal_specs/` 以外のフォルダにする場合は、そのフォルダが `.gitignore` に入っているか確認してください（入っていなければ、スキルが追加を提案します）。
- `SPECA_LOCAL_SPEC_DIR` を設定すると、`KEYWORDS` / `SPEC_URLS` は使われません。

### 手順 5. スキルで設計書を取得する
このリポジトリのフォルダで Claude Code を起動し、**ルートディレクトリを指定して**スキルを実行します。

```bash
cd speca
claude
```

```text
/internal-spec-fetch <ルートディレクトリのパス・ID・URL>
```

例：`/internal-spec-fetch https://example.atlassian.net/wiki/spaces/PAY/pages/123456` や `/internal-spec-fetch /shared/design/payment` など。

スキルは次の順で進みます。途中で2回、確認を求められます。

1. ルート以下を MCP で再帰的にたどり、Markdown の件数とツリーを表示する → **内容を確認して続行を指示する**
2. すべての Markdown を、ディレクトリ構成を保ち、内容を変えずに取得先へ保存する
3. `<取得先>/_FETCH_MANIFEST.json` に、取得元・版・SHA-256・新規／更新／変更なしを記録する
4. 取得元から消えたのにローカルに残っているファイルがあれば一覧にする → **削除するか答える**
5. 件数のまとめと、次に実行するコマンドを表示する

### 手順 6. 取得結果を確認する

```bash
find internal_specs -name '*.md' | sort          # 取得されたファイル
cat internal_specs/_FETCH_MANIFEST.json          # 取得元と版の記録
```

監査に含めたくないファイル（議事録など）があれば、`.env` で除外できます。

```bash
SPECA_LOCAL_SPEC_EXCLUDE=minutes/**,archive/**
```

### 手順 7. 監査を実行する

```bash
bash scripts/run_kokeshi.sh --workers 4
```

01a の実行時に、取得先から読み込んだ設計書の一覧がターミナルに表示されます。意図した文書がそろっているか確認してください。

```text
  01a (local): 12 documents from internal_specs -> outputs/01a_STATE.json
    - local://design/payment/gateway.md  sha256:3f9a1c0e7b2d  決済ゲートウェイ 設計書
    - local://requirements/payment.md    sha256:9be04d71a5c3  決済機能 要件定義書
    ...
```

その後 01b〜04 が自動で進みます。詳しくは [5. 実行する](#5-実行する) を見てください。

### 手順 8. 結果を見て、元の設計書までたどる
最終結果は `outputs/04_PARTIAL_*.json` です（見方は [6. 結果を見る](#6-結果を見る)）。どの設計書で監査したかは、次の3つのファイルでたどれます。

| ファイル | 分かること |
|---|---|
| `outputs/01b_SUBGRAPH_INDEX.json` | 設計書（`local://…`）ごとに、そこから抽出された状態遷移図の一覧 |
| `outputs/01a_STATE.json` | 監査に使った各ファイルの SHA-256（＝どの版で監査したか） |
| `internal_specs/_FETCH_MANIFEST.json` | そのファイルの取得元 URL・版・SHA-256 |

`01a_STATE.json` と `_FETCH_MANIFEST.json` の SHA-256 が一致すれば、監査に使った内容が取得元のその版と同じだと確認できます。

> 現状、個々の検出結果（property）には、元になった設計書が直接は記録されていません。検出結果の内容と `01b_SUBGRAPH_INDEX.json` の図の一覧を照らし合わせて特定してください。

### 設計書が更新されたとき
手順 5 のスキルをもう一度実行して取り直してから、**`--force` を付けて**監査を再実行します。付けないと、01b が処理済みの設計書を飛ばし、古い内容のまま監査が進みます。

```bash
bash scripts/run_kokeshi.sh --workers 4 --force
```

> **社内情報の取り扱い**：設計書の内容は LLM の提供元（01b は Anthropic、01e 以降を codex にするなら OpenAI も）に送られます。社内規程で許可されているか、事前に確認してください。`internal_specs/` と `outputs/` 以下は公開リポジトリに push しないでください。

---

## 1. 必要なもの

| ツール | 用途 | 確認コマンド |
|---|---|---|
| git | リポジトリの取得 | `git --version` |
| [uv](https://docs.astral.sh/uv/) | Python 環境 | `uv --version` |
| Node.js 20+ / npm | Claude Code CLI のインストール | `node --version` |
| Claude Code CLI | 01a / 01b の実行 | `claude --version` |
| OpenAI API キー | 01e〜04 を codex で実行する場合 | — |

> codex ランタイムは **Codex CLI を使わず OpenAI API を直接呼びます**。ChatGPT プランの `codex login` では動かないので、API の従量課金キー（`sk-...`）を用意してください。

## 2. セットアップ（最初の1回だけ）

```bash
git clone git@github.com:kokeshiM0chi/speca.git
cd speca
git checkout kokeshi-for-ly

# Python 依存（02c graph モード用の Tree-sitter も入れる）
uv sync --extra graph-02c

# Claude Code CLI とログイン（01a / 01b 用）
npm install -g @anthropic-ai/claude-code
claude auth login

# MCP サーバの登録と確認（01a / 01b 用）
bash scripts/setup_mcp.sh
bash scripts/setup_mcp.sh --verify
```

## 3. 監査対象の設定ファイルを用意する

`outputs/` に次の2ファイルが必要です。

**`outputs/TARGET_INFO.json`**：監査対象のリポジトリとコミット

```json
{
  "project_name": "geth-audit",
  "target_repo": "https://github.com/ethereum/go-ethereum",
  "target_commit": "v1.14.0",
  "target_language": "Go",
  "target_layer": "execution",
  "description": "go-ethereum v1.14.0"
}
```

**`outputs/BUG_BOUNTY_SCOPE.json`**：監査範囲と重大度の定義（無いと 01e で停止します）

```json
{
  "program_name": "geth-audit",
  "in_scope": ["core/", "eth/", "p2p/"],
  "out_of_scope": ["tests/", "docs/", "build/"],
  "severity_classification": {
    "CRITICAL": { "description": "Consensus failure, fund loss", "cwe": ["CWE-682"], "examples": [] },
    "HIGH":     { "description": "Node crash from remote input", "cwe": ["CWE-400"], "examples": [] },
    "MEDIUM":   { "description": "Partial DoS, info disclosure", "cwe": ["CWE-200"], "examples": [] },
    "LOW":      { "description": "Quality issues", "cwe": [], "examples": [] }
  }
}
```

各フィールドの詳しい説明は [設定ファイル](website/docs/getting-started/config-files.md) を参照してください。手で書く代わりに `npx speca-cli@latest init` を使って対話形式で作ることもできます。

## 4. `.env` を作る

```bash
cp .env.example .env
```

`.env` を開き、少なくとも次の項目を自分の環境に合わせて書き換えます。

```bash
# 01e〜04 を動かすランタイム（claude / codex / gemini / ollama など）
ORCHESTRATOR_RUNNER=codex

# codex の場合
OPENAI_API_KEY=sk-...
OPENAI_MODEL=gpt-6.1-sol
SPECA_API_REASONING_EFFORT=medium   # gpt-6.1-sol は low / medium / high / xhigh / max（none は不可）

# 02c を LLM / MCP なしで解決する（claude 以外では必須）
SPECA_02C_RESOLUTION=graph
SPECA_TARGET_WORKSPACE=target_workspace   # run_kokeshi.sh が自動で clone する場所

# 01a で集める仕様書（どちらもカンマ区切り）
KEYWORDS=geth,ethereum client,execution specs,EIP
SPEC_URLS=https://ethereum.github.io/execution-specs/src/,https://geth.ethereum.org/docs
```

その他の項目（gemini / ollama のキー、トークン数やターン数の上限など）は `.env.example` のコメントを見てください。

> **GPT-6.1 Sol などの新しいモデルについて**：GPT-6.x は Chat Completions API ではツールを使えないため、codex ランタイムは既定で **Responses API**（`/responses`）を使います。設定は不要です。
> - 1回の応答の上限 `SPECA_API_MAX_TOKENS`（既定 32768）には推論トークンも含まれます。ログに `response incomplete (max_output_tokens)` が出たら値を上げてください。
> - 既定では OpenAI 側に会話を保存しません（`store=false`。毎ターン会話全体を送り直す）。保存してよい場合は `OPENAI_RESPONSES_STORE=1` にすると、送信量が減ります。
> - 古いモデルや Chat Completions 互換のプロキシを使う場合は `OPENAI_API_MODE=chat` にします。

> `.env` は `.gitignore` 済みです。API キーを書いたファイルは **コミットしない** でください。

全フェーズを Claude で動かしたい場合は `ORCHESTRATOR_RUNNER=claude` にし、`SPECA_02C_RESOLUTION` の行を消すか `llm` にしてください（02c が tree-sitter MCP を使う本来の方式になります）。

## 4b. 社内の設計書・要件定義書を使う場合（任意）

Web 上の仕様書を集める代わりに、**フォルダに置いた Markdown の設計書** を入力にできます。

### ① 設計書を MCP で取得してフォルダに配置する（スキル `/internal-spec-fetch`）
設計書がある社内システム（Confluence、Notion、Google Drive、ファイルサーバなど）の MCP サーバーを Claude Code に接続しておき、このリポジトリで Claude Code を開いて、**ルートディレクトリを指定して**スキルを実行します。

```text
/internal-spec-fetch <ルートディレクトリのパス・ID・URL>
```

スキルは次の処理を行います。

1. MCP を使い、ルートディレクトリ以下を**再帰的に**たどって Markdown の文書を一覧にする（件数とツリーを表示して確認を求める）
2. すべての Markdown を取得し、**ディレクトリ構成を保ったまま、内容を一切変えずに** `internal_specs/` 以下に配置する（Markdown 以外の画像や PDF は取得しない）
3. 出どころ（取得元のパス・URL・版・SHA-256）を `internal_specs/_FETCH_MANIFEST.json` に記録する。前回からの新規・更新・変更なしも判定する
4. 取得元から消えたのにローカルに残っているファイルがあれば一覧にし、削除するかどうかを確認する
5. `.env` に `SPECA_LOCAL_SPEC_DIR` が無ければ追記し、次に実行するコマンドを案内する

`internal_specs/` は `.gitignore` 済みです。手作業でフォルダに Markdown を置いても同じように使えます。

### ② `.env` でフォルダを指定する

```bash
SPECA_LOCAL_SPEC_DIR=internal_specs                # 設計書を入れたフォルダ（絶対パスも可）
# SPECA_LOCAL_SPEC_INCLUDE=**/*.md,**/*.markdown   # 対象にするファイル（既定値）
# SPECA_LOCAL_SPEC_EXCLUDE=minutes/**,archive/**   # 除外するファイル（議事録など）
```

`SPECA_LOCAL_SPEC_DIR` を設定すると、`KEYWORDS` / `SPEC_URLS` は使われません。あとは手順 5 と同じく `bash scripts/run_kokeshi.sh` を実行します。

### 何が起きるか
- **01a**：Web を巡回せず、フォルダ内の Markdown を一覧にします（LLM は使いません）。隠しファイル（`.git` など）とシンボリックリンクは対象外です。
- 対象のファイルは `outputs/01a_local_specs/` に**コピーして保存**され、01b はこのコピーを読みます。
- **01b 以降**：通常の Web 仕様書の場合と同じように処理されます。

### どの設計書を入れたかの記録
`outputs/01a_STATE.json` に、処理した全ファイルが記録されます。

```json
{
  "url": "local://design/auth.md",
  "title": "認証基盤 設計書",
  "local_path": "outputs/01a_local_specs/design/auth.md",
  "source_path": "/Users/you/speca/internal_specs/design/auth.md",
  "sha256": "3f9a…",
  "size_bytes": 18234
}
```

- `sha256` を見れば、どの版の設計書で監査したかがわかります。
- `outputs/01a_local_specs/` には、実際に処理した内容そのものが残ります。
- 01a の実行時にも、一覧がターミナルに表示されます。

### 設計書を更新したとき
01a は毎回フォルダを読み直し、内容が変わったファイルがあれば警告を出します。ただし 01b は処理済みの設計書を飛ばすため、**更新内容を反映するには `--force` を付けて再実行**してください。

```bash
bash scripts/run_kokeshi.sh --workers 4 --force
```

> **社内情報の取り扱い**：設計書の内容は LLM の提供元（01b は Anthropic、01e 以降を codex にするなら OpenAI も）に送られます。社内規程で許可されているか、事前に確認してください。また、`outputs/` 以下（特に 01b の図や 03 / 04 の結果）にも設計書から派生した内容が含まれます。公開リポジトリには push しないでください。

## 5. 実行する

```bash
bash scripts/run_kokeshi.sh --workers 4
```

スクリプトは次の順で処理します。

1. `.env`、`outputs/TARGET_INFO.json`、`outputs/BUG_BOUNTY_SCOPE.json`、`claude` コマンドがそろっているか確認する
2. `target_workspace/` が無ければ、`TARGET_INFO.json` のリポジトリを clone し、指定コミットを checkout する
3. 01a と 01b を **claude** で実行する
4. 01e、02c、03、04 を **`.env` の `ORCHESTRATOR_RUNNER`** で実行する

起動時には `.env` から読み込んだキー名だけが表示され、値は表示されません。

```text
Loaded env file .env: ORCHESTRATOR_RUNNER, OPENAI_API_KEY, OPENAI_MODEL, ...
```

後ろに付けた引数は、そのまま `run_phase.py` に渡されます。

| 例 | 効果 |
|---|---|
| `--workers 4` | 各フェーズの並列ワーカー数 |
| `--max-concurrent 16` | 同時に実行する LLM 呼び出しの上限 |
| `--force` | 途中結果を無視して最初からやり直す |
| `--env-file .env.gemini` | 別の設定ファイルを使う（`SPECA_ENV_FILE=.env.gemini bash scripts/run_kokeshi.sh` でも可） |

途中で止まっても、もう一度同じコマンドを実行すれば処理済みの項目は飛ばして続きから再開します。

## 6. 結果を見る

| ファイル | 内容 |
|---|---|
| `outputs/04_PARTIAL_*.json` | **最終結果**。`CONFIRMED_VULNERABILITY` / `CONFIRMED_POTENTIAL` が要確認の脆弱性 |
| `outputs/03_PARTIAL_*.json` | 監査（証明の試み）の結果 |
| `outputs/01e_PARTIAL_*.json` | 生成されたセキュリティプロパティ |
| `outputs/{phase}_RUN_MANIFEST.json` | 使ったモデルと設定の記録（codex など API ランタイムのみ） |
| `outputs/logs/` | 各バッチの実行ログ |

TUI で一覧するには次のコマンドを使います。

```bash
npx speca-cli@latest browse outputs/04_PARTIAL_*.json
```

## 7. フェーズを個別に実行する

スクリプトを使わずに、特定のフェーズだけ実行することもできます。この場合も `.env` は自動で読み込まれます。

```bash
# 状態確認（どのランタイムが使えるか）
uv run python3 scripts/run_phase.py --list-runtimes

# 03 と 04 だけやり直す
uv run python3 scripts/run_phase.py --phase 03 04 --force --workers 4

# 一時的に別のランタイムで実行する（コマンドラインのフラグが .env より優先）
uv run python3 scripts/run_phase.py --phase 04 --runtime claude
```

設定値の優先順位は **コマンドラインのフラグ > シェルで export した値 > `.env`** です。

## 8. うまくいかないとき

| 症状 | 対処 |
|---|---|
| `ERROR: .env not found` | `cp .env.example .env` で作成する |
| `ERROR: outputs/TARGET_INFO.json not found` | 手順 3 のファイルを作成する |
| `--list-runtimes` で codex が `[..]` のまま | `.env` の `OPENAI_API_KEY` が空になっていないか確認する |
| `02c(graph): SPECA_TARGET_WORKSPACE not set/found` | `target_workspace/` が存在するか、`uv sync --extra graph-02c` を済ませたか確認する |
| 01a / 01b が MCP エラーで失敗する | `bash scripts/setup_mcp.sh --verify` と `claude auth login` を確認する |
| 監査対象のコミットを変えたい | `TARGET_INFO.json` を書き換え、`rm -rf target_workspace` してから再実行する |

### 制限事項
- codex などの API ランタイムでモデルが使えるツールは Read / Grep / Glob / Write だけです。01a / 01b を claude で実行するのはこのためです。
- モデルによって結果の量と質は変わります。同じ対象を比較するときはモデルをそろえてください。

## 関連ドキュメント
- [README.md](README.md)：プロジェクト全体の概要
- [Multi-runtime バックエンド](website/docs/operations/multi-runtime.md)：各ランタイムの詳細と `.env` の読み込みルール
- [設定ファイル](website/docs/getting-started/config-files.md)：`TARGET_INFO.json` と `BUG_BOUNTY_SCOPE.json` のスキーマ
- [パイプライン概要](website/docs/pipeline/overview.md)：各フェーズの役割
