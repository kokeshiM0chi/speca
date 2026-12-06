# README for kokeshi-for-ly — Codex で社内設計書を監査する手順

このブランチ（`kokeshi-for-ly`）は、**Codex と OpenAI API だけで動きます。Claude は不要です。**
社内システムにある設計書・要件定義書（Markdown）を入力にして、[README.md](README.md) と同じ **01a → 01b → 01e → 02c → 03 → 04** の監査を行います。

```text
社内システム ──(MCP)──▶ Codex の $internal-spec-fetch ──▶ internal_specs/
                                                          │  .env の SPECA_LOCAL_SPEC_DIR
                                                          ▼
                       bash scripts/run_kokeshi.sh ──▶ outputs/04_PARTIAL_*.json
                       （01a〜04 をすべて OpenAI API の gpt-6.1-sol で実行）
```

| 何を | どこで設定するか |
|---|---|
| OpenAI API キー、モデル、推論の深さ、設計書の取得先 | `.env`（このリポジトリ内。git には入らない） |
| 社内システムの MCP | Codex の設定（`codex mcp add` または `~/.codex/config.toml`） |
| 監査対象のリポジトリとコミット | `outputs/TARGET_INFO.json` |
| 監査の範囲と重大度 | `outputs/BUG_BOUNTY_SCOPE.json` |

---

## クイックスタート：`~/.codex/config.toml` に MCP を設定済みの場合

会社のパソコンなど、社内システムの MCP サーバーがすでに `~/.codex/config.toml` に設定されている場合の、最初から監査結果が出るまでの手順です。各手順の詳細は、後ろの節 1〜11 にあります。

> **ポイント**：`~/.codex/config.toml` の中身（`command`、`args`、`timeout` など）を SPECA にコピーしたり、`.env` に書いたりする必要はありません。SPECA で使うのは `[mcp_servers.<名前>]` の **`<名前>`** だけです。

### Q1. リポジトリと依存を用意する（初回のみ）

```bash
git clone git@github.com:kokeshiM0chi/speca.git
cd speca
git checkout kokeshi-for-ly
uv sync --extra graph-02c
brew install ripgrep            # macOS の場合
```

### Q2. 使う MCP サーバーの「名前」を確認する

設定済みの MCP サーバーの一覧を表示します。

```bash
codex mcp list
```

`~/.codex/config.toml` を直接見る場合は、`[mcp_servers.` で始まる行が各サーバーの名前です。

```bash
grep -n '^\[mcp_servers\.' ~/.codex/config.toml
```

```text
12:[mcp_servers.confluence]          ← 名前は confluence
20:[mcp_servers.confluence.env]      ← これは confluence の環境変数の表（名前ではない）
25:[mcp_servers.fileserver]          ← 名前は fileserver
```

設計書があるシステムのサーバーの名前を控えておきます（以下の例では `confluence`）。

### Q3. その MCP が Codex から使えるか確認する

このリポジトリのフォルダで Codex を起動します。

```bash
cd speca
codex
```

Codex の中で、次の2つを確認します。

1. `/mcp` と入力し、控えた名前のサーバーにエラーが出ていないこと（ツールの一覧が表示されること）。
2. 設計書のルートを1階層だけ一覧にできること。Codex に次のように頼みます。

   ```text
   confluence の MCP で <ルートディレクトリ> の直下を一覧にして。中身は取得しないで。
   ```

   一覧が返ってくれば準備完了です。エラーになる場合は、下の「Q3 でうまくいかないとき」を見てください。

確認が終わったら、Codex はいったん終了して構いません（`/exit` または Ctrl+C）。

#### Q3 でうまくいかないとき

| 症状 | 対処 |
|---|---|
| `/mcp` にサーバーが出てこない | `~/.codex/config.toml` の TOML の書き間違い（`mcp_servers` のつづり、引用符の閉じ忘れ）を確認し、Codex を起動し直す |
| 起動のタイムアウトになる | そのサーバーの表 `[mcp_servers.<名前>]` の中に `startup_timeout_sec = 60` を追加する |
| 一覧の取得がタイムアウトになる | 同じ表の中に `tool_timeout_sec = 180` を追加する |
| 認証エラーになる | OAuth なら `codex mcp login <名前>`。トークンを環境変数で渡している（`env_vars` や `bearer_token_env_var`）なら、その環境変数が設定されたシェルから `codex` を起動しているか確認する |

### Q4. `.env` を作る

```bash
cp .env.example .env
```

`.env` を開き、`OPENAI_API_KEY=` に API キー（`sk-...`）を記入します。ほかの項目はテンプレートのままで動きます。MCP に関する項目はありません。

```bash
uv run python3 scripts/run_phase.py --list-runtimes   # [OK] codex と表示されれば OK
```

### Q5. 設計書を取得する

もう一度 Codex を起動し、Q2 で控えた名前を `server=` に指定してスキルを実行します。

```bash
codex
```

```text
$internal-spec-fetch <ルートディレクトリ> server=confluence
```

スキルは次のように進みます。

1. ルート以下を再帰的にたどり、**Markdown の件数とツリーの先頭を表示**します → 内容を見て「続けて」と答えます（対象が違えば、ここでやめてルートを指定し直す）。
2. すべての Markdown を `internal_specs/` に、ディレクトリ構成を保ったまま保存します。
3. `internal_specs/_FETCH_MANIFEST.json` に取得元と版を記録します。
4. 前回取得したのに今回は無かったファイルがあれば一覧が出ます → 削除するかどうか答えます（初回は出ません）。
5. 件数のまとめと、次に実行するコマンドが表示されます。

取得結果を確認します（Codex を終了してから、またはもう1つのターミナルで）。

```bash
find internal_specs -name '*.md' | sort | head -20
cat internal_specs/_FETCH_MANIFEST.json | head -40
```

議事録など監査に不要なものが混ざっていれば、`.env` に除外の設定を追加します（例：`SPECA_LOCAL_SPEC_EXCLUDE=minutes/**,archive/**`）。

### Q6. 監査対象の設定ファイルを作る（スキル `$audit-target-setup`）

監査するコードのリポジトリ URL を渡すと、スキルが `TARGET_INFO.json`（監査対象のリポジトリとコミット）と `BUG_BOUNTY_SCOPE.json`（監査の範囲・重大度・信頼の前提）を作ります。Q5 で取得した設計書を読んで、**設計書に書かれた機能を実装しているコード**を監査範囲として提案します。そのため、設計書を取得した後に実行してください。

```bash
codex
```

事前に、`gh` で GitHub（会社の GitHub Enterprise ならそのホスト）にログインしておきます。スキルは GitHub へのアクセス（リポジトリ情報・タグの一覧・コミットの解決・clone）をすべて `gh` で行います。

```bash
gh auth status                                   # github.com
gh auth status --hostname github.example.com     # GitHub Enterprise の場合
# ログインしていなければ: gh auth login --hostname <ホスト>
```

```text
$audit-target-setup <リポジトリ> ref=<タグ・ブランチ・コミット> output-dir=outputs-trial
```

- `<リポジトリ>`：GitHub の URL（`https://github.example.com/company/payment-api`、`git@github.example.com:company/payment-api.git`）または `company/payment-api`。GitHub Enterprise の場合は、ホストが分かるよう URL で指定してください。
- `ref=`：監査するタグ・ブランチ・コミット。省略すると、スキルが `gh` で既定のブランチと最近のリリース・タグを表示して確認します。再現性のため、リリースタグの指定がおすすめです。
- `output-dir=`：結果の出力先。Q7・Q8 で `run_kokeshi.sh` に渡す `--output-dir` と**同じ値**にします（省略すると `.env` の `SPECA_OUTPUT_DIR`、それも無ければ `outputs`）。

スキルは次の順で進みます。

1. `gh auth status` でログインを確認し、`gh repo view` でリポジトリの説明・言語・既定のブランチを取得する
2. 指定した ref を `gh api` で**コミット SHA に固定**し、`gh repo clone` で `target_workspace/` に clone する（言語とフォルダ構成も集計する）
3. 設計書を読み、該当するコードの場所を探す
4. 次の内容を提示する → **確認して、必要なら修正を指示する**
   - 監査対象：リポジトリ、ref、コミット、言語
   - 監査範囲：対象にするフォルダ（それぞれ、どの設計書に対応するか）と、対象外にするフォルダ（テスト・ドキュメント・外部ライブラリなど）
   - 重大度の定義：CRITICAL / HIGH / MEDIUM / LOW
   - 信頼の前提：たとえば「管理画面は社内ネットワークからしかアクセスできない」など
5. 2つのファイルを出力先に書き出し、監査範囲のパスが実在するかを検証する
6. 次に実行するコマンドを表示する

> **信頼の前提は慎重に確認してください。** 04 では、ここに書いた前提を破らないと成立しない検出結果を「誤検知」として落とします。前提を広く書きすぎると、本物の脆弱性も落ちてしまいます。スキルは、設計書に書かれているかユーザーが認めた前提だけを入れるようにしています。

clone に失敗する場合は、まずターミナルで `gh repo clone <リポジトリ>` が通るか確認してください。組織で SSO を使っている場合は `gh auth refresh -h <ホスト> -s repo` で権限を付け直し、`gh` の git プロトコルが SSH（`gh config get git_protocol -h <ホスト>`）なら SSH キーの登録も必要です。`run_kokeshi.sh` が監査対象を clone し直すときも、同じく `gh` を使います（`.env` の `SPECA_TARGET_VIA=git` で git に切り替え可能）。手で書く場合の書き方は [4. 監査対象の設定ファイルを用意する](#4-監査対象の設定ファイルを用意する) にあります。

### Q7. まず数件で試す（おすすめ）

いきなり全件で実行せず、**設計書2〜3件で一度最後まで通して**、設定と結果を確認します。件数は、Q5 でスキルに指定するルート（URL・パス）で調整します。設計書が数件しか入っていないサブフォルダ（または子ページの少ないページ）を指定してください。スキルは保存の前に件数を表示するので、多すぎればそこでやめて、狭いルートを指定し直します。

```text
$internal-spec-fetch <小さいサブフォルダのURL・パス> server=confluence
```

実行します。

```bash
bash scripts/run_kokeshi.sh --max-concurrent 2 --output-dir outputs-trial
```

`--output-dir outputs-trial` を付けると、試しの結果が本番の `outputs/` と混ざりません（以下の確認では `outputs/` を `outputs-trial/` に読み替えてください）。

試したあとに確認すること：

| 確認するもの | 見る場所 | 問題が無い状態 |
|---|---|---|
| 設計書が読み込まれたか | 01a の表示 | `N documents` の件数と名前が、取得したファイルと一致する |
| API エラーが無いか | `grep -l api_error outputs/logs/*` | 何も表示されない |
| モデルの設定 | `outputs/01b_RUN_MANIFEST.json` など | `"model": "gpt-6.1-sol"`、`"reasoning_effort": "medium"` |
| 図の抜き出しが妥当か | `outputs/graphs/batch_*/` の `.mmd` | 設計書の処理の流れや条件が状態遷移になっている |
| プロパティが生成されたか | `outputs/01e_PARTIAL_*.json` | `properties` が空でない |
| 最後まで完了したか | 最終行の表示 | `Done. Results: outputs/04_PARTIAL_*.json` |
| おおよその費用 | 各バッチの `+$…, total=$…` | 全件に広げたときの見積もりに使う（実際は表示の約 2/3） |

問題が無ければ全件に広げます。Q5 のスキルを、広いルートを指定して実行し直してから Q8 に進みます。

- Q8 のコマンドは出力先を指定しないので、本番の結果は `outputs/` に一から作られます（試しの結果は `outputs-trial/` に残ります）。試しと同じ `--output-dir outputs-trial` を付けて実行すると、試した数件の結果を再利用し、残りの設計書だけを追加で処理します。
- 試したあと設定（モデル、推論の深さ、`BUG_BOUNTY_SCOPE.json` など）を変えた場合は、`--force` を付けて最初からやり直します。

### Q8. 監査を実行する（全件）

```bash
bash scripts/run_kokeshi.sh
```

最初に表示される `01a (local): N documents from internal_specs` の一覧で、意図した設計書がそろっているか確認します。その後 01b〜04 が自動で進みます（すべて OpenAI API の gpt-6.1-sol で実行され、MCP は使いません）。

### Q9. 結果を見る

最終結果は `outputs/04_PARTIAL_*.json` です。`CONFIRMED_VULNERABILITY` / `CONFIRMED_POTENTIAL` が要確認の脆弱性です。見方と、元の設計書までたどる方法は [8. 結果を見る](#8-結果を見る) にあります。

### 2回目以降（設計書が更新されたとき）

```bash
codex                                                          # Codex で
$internal-spec-fetch <ルートディレクトリ> server=confluence      # 取り直し（更新・削除が一覧で表示される）
```

```bash
bash scripts/run_kokeshi.sh --force                # --force を付けて監査し直す
```

---

## 1. 必要なもの

| ツール | 用途 | 確認コマンド |
|---|---|---|
| git | リポジトリの取得 | `git --version` |
| [uv](https://docs.astral.sh/uv/) | Python 環境 | `uv --version` |
| Codex CLI | 設計書の取得（スキルの実行）、リポジトリの操作 | `codex --version` |
| GitHub CLI（`gh`） | 監査対象リポジトリの情報取得と clone（`gh auth login` 済みであること） | `gh auth status` |
| ripgrep | 監査中のコード検索 | `rg --version` |
| **OpenAI API キー** | 監査パイプライン（01b〜04）の実行 | — |

> **API キーは別途必要です。** Codex CLI に ChatGPT アカウントでログインしていても、監査パイプライン（`run_kokeshi.sh`）は **API キー（`sk-...`）で OpenAI API を直接呼びます**。Codex CLI のログインは、設計書の取得（手順 6）にだけ使います。

## 2. セットアップ（最初の1回だけ）

```bash
git clone git@github.com:kokeshiM0chi/speca.git
cd speca
git checkout kokeshi-for-ly

uv sync --extra graph-02c       # Python 依存（02c の graph モード用 Tree-sitter を含む）
brew install ripgrep            # macOS の場合。Linux は apt install ripgrep など
```

## 3. 社内システムの MCP を確認する

**SPECA 側に MCP の設定を書く必要はありません**（`.env` にもこのリポジトリにも書きません）。MCP サーバーは Codex が `~/.codex/config.toml` の設定で起動・接続し、設計書を取得するスキル（手順 6）は、Codex が接続済みの MCP のツールをそのまま使います。

```text
~/.codex/config.toml
[mcp_servers.confluence]   ← SPECA で使うのは、この「名前」（confluence）だけ
command = "..."            ┐
args = [...]               │ Codex が MCP サーバーを起動するための値。
startup_timeout_sec = ...  │ SPECA は読まないので、会社で設定済みの値のままでよい
tool_timeout_sec = ...     ┘
```

### 3-1. すでに `~/.codex/config.toml` に設定がある場合（会社のパソコンなど）
追加の作業はありません。通しの手順は冒頭の [クイックスタート](#クイックスタートcodexconfigtoml-に-mcp-を設定済みの場合) にあります。要点は次の2点です。

```bash
codex mcp list        # 設計書のあるシステムの MCP が表示され、使える状態か
```

1. 一覧に表示された **名前**（`[mcp_servers.<名前>]` の `<名前>`）を控えておく。手順 6 で、複数の MCP があるときに `server=<名前>` として指定します。
2. Codex を起動して `/mcp` を開き、その MCP にエラーが出ていないことを確認する。

### 3-2. まだ登録していない場合

```bash
# 例1：ローカルで起動する MCP サーバー
codex mcp add confluence -- npx -y <MCPサーバーのパッケージ>

# 例2：OAuth でログインする MCP サーバー
codex mcp login confluence

codex mcp list                  # 登録されているか確認
```

細かい設定は `~/.codex/config.toml` のサーバーの表 `[mcp_servers.<名前>]` の中に書きます。

```toml
[mcp_servers.confluence]
command = "npx"
args = ["-y", "<MCPサーバーのパッケージ>"]
startup_timeout_sec = 60          # 起動待ち（既定 10 秒）。社内プロキシ越しの npx は遅いので長めに
tool_timeout_sec = 180            # ツール1回の待ち時間（既定 60 秒）。大きなページの取得用
env_vars = ["CONFLUENCE_TOKEN"]   # トークンはシェルの環境変数から渡す（ファイルに直接書かない）

[mcp_servers.confluence.env]      # 値を直接渡す環境変数（値は文字列のみ）
CONFLUENCE_BASE_URL = "https://example.atlassian.net/wiki"
```

- タイムアウトは必ず `[mcp_servers.<名前>]` の中に書きます（ファイルの先頭や `env` の中に書くと無視されるかエラーになる）。
- HTTP の MCP サーバーなら `command` / `args` の代わりに `url = "https://..."` と `bearer_token_env_var = "<トークンの環境変数名>"` を書きます。
- 編集後は Codex を起動し直し、`codex mcp list` で確認します。

> MCP の設定は**このリポジトリには書きません**（トークンがリポジトリに残らないようにするため）。この MCP を使うのは設計書を取得するときだけで、監査パイプラインは使いません。

## 4. 監査対象の設定ファイルを用意する

`outputs/` に次の2ファイルを置きます。

**`outputs/TARGET_INFO.json`**：監査するリポジトリとコミット

```json
{
  "project_name": "payment-audit",
  "target_repo": "git@github.example.com:company/payment-service.git",
  "target_commit": "v2.3.0",
  "target_language": "Go",
  "target_layer": "application",
  "description": "payment-service v2.3.0"
}
```

`target_repo` は、このマシンから `git clone` できる URL にします。`run_kokeshi.sh` がこれを `target_workspace/` に clone します。

**`outputs/BUG_BOUNTY_SCOPE.json`**：監査の範囲と重大度の定義（無いと 01e で停止します）

```json
{
  "program_name": "payment-audit",
  "in_scope": ["internal/payment/", "internal/auth/", "api/"],
  "out_of_scope": ["test/", "docs/", "tools/"],
  "severity_classification": {
    "CRITICAL": { "description": "不正送金、認証回避", "cwe": ["CWE-287", "CWE-862"], "examples": [] },
    "HIGH":     { "description": "他ユーザーのデータ参照・改ざん", "cwe": ["CWE-639", "CWE-863"], "examples": [] },
    "MEDIUM":   { "description": "情報漏えい、部分的な DoS", "cwe": ["CWE-200", "CWE-400"], "examples": [] },
    "LOW":      { "description": "品質上の問題", "cwe": [], "examples": [] }
  }
}
```

各フィールドの詳しい説明は [設定ファイル](website/docs/getting-started/config-files.md) にあります。

## 5. `.env` を作る

```bash
cp .env.example .env
```

`.env` を開き、**`OPENAI_API_KEY` を記入**します。そのほかの項目は、テンプレートの値のままで動きます。

```bash
ORCHESTRATOR_RUNNER=codex                 # 全フェーズを OpenAI API で実行
OPENAI_API_KEY=sk-...                     # ← 記入する
OPENAI_MODEL=gpt-6.1-sol
SPECA_API_REASONING_EFFORT=medium

SPECA_02C_RESOLUTION=graph                # 02c を MCP なしで実行
SPECA_TARGET_WORKSPACE=target_workspace   # 監査対象のコードの置き場所（自動で clone）

SPECA_LOCAL_SPEC_DIR=internal_specs       # 設計書の取得先 ＝ SPECA が読む場所
```

必要に応じて書く項目：

| 項目 | 使うとき | 例 |
|---|---|---|
| `SPECA_LOCAL_SPEC_EXCLUDE` | 議事録など、監査に入れたくないファイルがある | `minutes/**,archive/**` |
| `SPECA_LOCAL_SPEC_INCLUDE` | 対象を特定のフォルダに絞りたい | `design/**,requirements/**` |
| `SPECA_API_MAX_TOKENS` | ログに `response incomplete (max_output_tokens)` が出る | `65536`（既定 32768） |
| `OPENAI_RESPONSES_STORE` | OpenAI 側に会話を保存して送信量を減らしたい（社内規程を確認のうえで） | `1`（既定 `0` ＝保存しない） |

> `.env` は `.gitignore` 済みです。API キーを書いたファイルを**コミットしない**でください。

書けたら、OpenAI API が使える状態か確認します。

```bash
uv run python3 scripts/run_phase.py --list-runtimes
```

`[OK] codex` と表示され、その下に `OPENAI_MODEL: gpt-6.1-sol` と `OPENAI_API_KEY is set.` が出ていれば準備完了です。

## 6. 設計書を取得する（Codex のスキル `$internal-spec-fetch`）

このリポジトリのフォルダで Codex を起動し、**ルートディレクトリを指定して**スキルを実行します。

```bash
cd speca
codex
```

```text
$internal-spec-fetch <ルートディレクトリのパス・ID・URL> [server=<MCPの名前>]
```

- `<ルートディレクトリ>`：取得したい設計書のフォルダ（またはページ）。書き方は MCP サーバーによって異なり、そのシステムでのパス・ID・URL のいずれかです。
- `server=<MCPの名前>`：`~/.codex/config.toml` の `[mcp_servers.<名前>]` の名前。**MCP が複数登録されている場合に指定**します。省略すると、スキルが文書を読めそうな MCP を探し、候補が複数あれば確認を求めます。

例：
```text
$internal-spec-fetch https://example.atlassian.net/wiki/spaces/PAY/pages/123456 server=confluence
$internal-spec-fetch /shared/design/payment server=fileserver
```

`/skills` と入力すると、使えるスキルの一覧を確認できます。スキルを追加・更新した直後は、Codex を起動し直してください。

スキルは次の順で進みます。途中で2回、確認を求められます。

1. MCP でルート以下を再帰的にたどり、Markdown の件数とツリーを表示する → **内容を確認して続行を指示する**
2. すべての Markdown を、**ディレクトリ構成を保ち、内容を変えずに** `internal_specs/` に保存する
3. `internal_specs/_FETCH_MANIFEST.json` に、取得元・版・SHA-256・新規／更新／変更なしを記録する
4. 取得元から消えたのにローカルに残っているファイルがあれば一覧にする → **削除するか答える**
5. 件数のまとめと、次に実行するコマンドを表示する

取得結果を確認します。

```bash
find internal_specs -name '*.md' | sort          # 取得されたファイル
cat internal_specs/_FETCH_MANIFEST.json          # 取得元と版の記録
```

> 手作業で `internal_specs/` に Markdown を置いても同じように使えます。

## 7. 監査を実行する

```bash
bash scripts/run_kokeshi.sh
```

スクリプトは次の順で処理します。

1. `.env`、`TARGET_INFO.json`、`BUG_BOUNTY_SCOPE.json` がそろっているか確認する（ripgrep が無ければ警告を出す）
2. `target_workspace/` が無ければ、監査対象のリポジトリを clone し、指定のコミットに合わせる
3. 01a〜04 を **すべて `gpt-6.1-sol`（OpenAI API）で**実行する
   - **01a**：`internal_specs/` の Markdown を一覧にし、`outputs/01a_local_specs/` にコピーして記録する（LLM は使わない）
   - **01b**：設計書ごとに状態遷移図（`.mmd`）と不変条件を抜き出す
   - **01e**：セキュリティプロパティを生成する
   - **02c**：プロパティを、監査対象コードの該当箇所に対応づける（LLM を使わない graph モード）
   - **03**：プロパティがコード上で成り立つかを証明しようとし、証明が破れた箇所を脆弱性の候補にする
   - **04**：誤検知を落とし、重大度を付け直す

01a では、読み込んだ設計書の一覧が表示されます。意図した文書がそろっているか確認してください。

```text
  01a (local): 12 documents from internal_specs -> outputs/01a_STATE.json
    - local://design/payment/gateway.md  sha256:3f9a1c0e7b2d  決済ゲートウェイ 設計書
    - local://requirements/payment.md    sha256:9be04d71a5c3  決済機能 要件定義書
```

後ろに付けた引数は、そのまま `run_phase.py` に渡されます。

| 例 | 効果 |
|---|---|
| `--max-concurrent 8` | **同時に実行する API 呼び出しの上限**（既定 8）。試すときは `2` など小さく、OpenAI のレート制限（429 エラー）が出るときも小さくする。大きくすると速くなるが、同時に使うトークン量も増える |
| `--workers 4` | 処理単位（バッチ）に付ける番号 `W0`〜`W3` の数で、ログやファイル名に使われるだけ。**同時実行数は変わらない**（既定 4。指定不要） |
| `--force` | 途中結果を無視して最初からやり直す |
| `--output-dir <フォルダ>` | 結果の出力先を指定する（既定は `outputs`）。詳しくは下の「出力先を指定する」 |

途中で止まっても、同じコマンドをもう一度実行すれば、処理済みの項目は飛ばして続きから再開します。

### 出力先を指定する

結果は既定で `outputs/` に出力されます。別のフォルダに出したい場合は、`--output-dir` で指定します。

```bash
bash scripts/run_kokeshi.sh --output-dir outputs-trial          # リポジトリ内
bash scripts/run_kokeshi.sh --output-dir /data/speca/payment    # リポジトリの外
```

毎回同じ場所に出すなら、`.env` に書いておくこともできます（`--output-dir` を付けた場合はそちらが優先）。

```bash
SPECA_OUTPUT_DIR=/data/speca/payment
```

- **出力先ごとに、結果は独立しています。** 試しの実行と本番の実行を別のフォルダに分ければ、互いの途中結果が混ざりません。続きから再開するときは、同じ出力先を指定してください。
- **`TARGET_INFO.json` と `BUG_BOUNTY_SCOPE.json` は出力先のフォルダから読みます。** 出力先に無く `outputs/` にある場合は、自動でコピーされます。出力先ごとに監査対象や範囲を変えたい場合は、出力先のフォルダにあるファイルを書き換えます。
- **リポジトリの中に出力する場合は、`outputs-` で始まる名前にしてください**（例：`outputs-trial`、`outputs-payment`）。この名前は `.gitignore` 済みです。それ以外の名前でリポジトリ内に出力すると、git の対象外になっていない旨の警告が出ます（監査結果には設計書由来の内容が含まれるため）。
- 監査対象のコード（`target_workspace/`）と設計書（`internal_specs/`）の置き場所は、出力先を変えても変わりません。

## 8. 結果を見る

| ファイル | 内容 |
|---|---|
| `outputs/04_PARTIAL_*.json` | **最終結果**。`CONFIRMED_VULNERABILITY` / `CONFIRMED_POTENTIAL` が要確認の脆弱性 |
| `outputs/03_PARTIAL_*.json` | 監査（証明の試み）の結果 |
| `outputs/01e_PARTIAL_*.json` | 生成されたセキュリティプロパティ |
| `outputs/graphs/` | 01b が設計書から作った状態遷移図（`.mmd`） |
| `outputs/{phase}_RUN_MANIFEST.json` | 使ったモデル・推論の深さ・設定の記録 |
| `outputs/logs/` | 各バッチの実行ログ（API のエラーもここに出る） |

### どの設計書で監査したかをたどる

| ファイル | 分かること |
|---|---|
| `outputs/01b_SUBGRAPH_INDEX.json` | 設計書（`local://…`）ごとに、そこから抜き出した状態遷移図の一覧 |
| `outputs/01a_STATE.json` | 監査に使った各ファイルの SHA-256（＝どの版で監査したか） |
| `internal_specs/_FETCH_MANIFEST.json` | そのファイルの取得元 URL・版・SHA-256 |

`01a_STATE.json` と `_FETCH_MANIFEST.json` の SHA-256 が一致すれば、監査に使った内容が取得元のその版と同じだと確認できます。

> 現状、個々の検出結果（property）には元の設計書が直接は記録されていません。検出結果の内容と `01b_SUBGRAPH_INDEX.json` の図の一覧を照らし合わせて特定してください。

## 9. 設計書が更新されたとき

手順 6 のスキルで取り直してから、**`--force` を付けて**監査を再実行します。付けないと、01b が処理済みの設計書を飛ばし、古い内容のまま監査が進みます。

```bash
bash scripts/run_kokeshi.sh --force
```

## 10. フェーズを個別に実行する

```bash
uv run python3 scripts/run_phase.py --phase 03 04 --force   # 03 と 04 だけやり直す
```

`.env` は自動で読み込まれます。設定値の優先順位は **コマンドラインのフラグ > シェルで export した値 > `.env`** です。

## 11. うまくいかないとき

| 症状 | 対処 |
|---|---|
| `ERROR: .env not found` | `cp .env.example .env` で作る |
| `ERROR: <出力先>/TARGET_INFO.json not found` | `$audit-target-setup` の `output-dir=` と `run_kokeshi.sh` の `--output-dir` がそろっているか確認する（ほかの `outputs*/` で見つかれば、エラーに正しいコマンドが表示される）。どこにも無ければ、スキルで提示された内容に OK と答えて書き出しまで進める |
| `ERROR: 01a local mode: ... is not a directory` | 手順 6 で設計書を取得したか、`SPECA_LOCAL_SPEC_DIR` のパスが正しいか確認する |
| `--list-runtimes` で codex が `[..]` のまま | `.env` の `OPENAI_API_KEY` が空になっていないか確認する |
| ログ（`outputs/logs/`）に `api_error` の `401` | API キーが間違っている、または無効 |
| ログに `api_error` の `400` | ログに出ているエラーの内容を確認する（モデル名や推論の深さの指定が正しいか） |
| `response incomplete (max_output_tokens)` | `.env` の `SPECA_API_MAX_TOKENS` を上げる（例：`65536`） |
| `02c(graph): SPECA_TARGET_WORKSPACE not set/found` | `target_workspace/` が存在するか、`uv sync --extra graph-02c` を済ませたか確認する |
| `gh is not installed or not logged in to <ホスト>` | `gh auth login --hostname <ホスト>` でログインする |
| `ref '...' not found` | タグ・ブランチ名を確認する（`gh release list --repo <リポジトリ>`、`gh api repos/<OWNER>/<NAME>/branches --jq '.[].name'`） |
| Codex でスキルが出てこない | このリポジトリのフォルダで `codex` を起動しているか確認し、Codex を起動し直す |
| スキルが「MCP が無い」と言う | `codex mcp list` で社内 MCP が登録されているか確認する |
| スキルが別の MCP を使おうとする | `server=<名前>` で `~/.codex/config.toml` の名前を指定する |
| MCP の起動やツール呼び出しがタイムアウトする | `~/.codex/config.toml` のそのサーバーの表で `startup_timeout_sec` / `tool_timeout_sec` を長くする |
| 監査対象のコミットを変えたい | `TARGET_INFO.json` を書き換え、`rm -rf target_workspace` してから再実行する |

### 制限事項
- 監査パイプラインで、モデルが使えるのはファイルの読み書きと検索（Read / Grep / Glob / Write）だけです。Web 上の仕様書を自動で集める機能（01a の Web 巡回）は Claude が必要なため、このブランチでは使いません。
- 表示される費用は、Claude の単価で計算した見積もりです。gpt-6.1-sol では実際の約 1.5 倍の金額が表示されます（予算の上限としては安全側です）。
- モデルによって検出結果の量と質は変わります。同じ対象を比較するときはモデルをそろえてください。

> **社内情報の取り扱い**：設計書の内容は OpenAI に送られます。社内規程で許可されているか、事前に確認してください。`internal_specs/` と `outputs/` 以下には設計書由来の内容が含まれます。このブランチではどちらも `.gitignore` 済みですが、公開リポジトリには絶対に push しないでください。

---

## 付録：Claude で動かす場合

Claude Code が使える環境では、`.env` で `ORCHESTRATOR_RUNNER=claude` にすると全フェーズを Claude で実行します（`npm install -g @anthropic-ai/claude-code`、`claude auth login`、`bash scripts/setup_mcp.sh` が必要）。スキルは Claude Code では `/internal-spec-fetch <ルート>` で実行できます。

`SPECA_LOCAL_SPEC_DIR` を設定せずに Web 上の仕様書（`KEYWORDS` / `SPEC_URLS`）を使う場合、01a / 01b は Claude で、01e〜04 は codex で実行されます。

## 関連ドキュメント
- [AGENTS.md](AGENTS.md)：Codex 向けのプロジェクト説明
- [README.md](README.md)：プロジェクト全体の概要
- [Multi-runtime バックエンド](website/docs/operations/multi-runtime.md)：各ランタイムの詳細と `.env` の読み込みルール
- [設定ファイル](website/docs/getting-started/config-files.md)：`TARGET_INFO.json` と `BUG_BOUNTY_SCOPE.json` のスキーマ
- [パイプライン概要](website/docs/pipeline/overview.md)：各フェーズの役割
