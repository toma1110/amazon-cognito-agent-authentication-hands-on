# CognitoとAgentCoreの認証・認可を境界ごとに確かめる

この実習では、架空の更新状況を返すLambdaを一つだけ用意します。利用者はCognitoから取得したアクセストークンでAgentCore Runtimeを呼びます。Runtimeは専用のワークロードIDを使い、AgentCore IdentityからGateway向けのM2Mアクセストークンを取得します。Gatewayはそのトークンを確認し、自身の実行ロールでLambdaを呼び出します。

| 境界 | 確かめる条件 |
| --- | --- |
| 利用者 → Runtime | 専用の利用者用App Client、`faq/agent.invoke`、`token_use=access` |
| Runtime → Gateway | 専用OAuth資格情報プロバイダーのM2M、M2M用App Client、`faq/status.read` |
| Gateway → Lambda | 専用Gatewayロールが対象のLambdaを呼べるIAM権限 |

**第38講で実習する方**は、手順1〜5を順に進め、今回作った環境を片付けます。**第9章の準備で戻ってきた方**は、別の新しい環境を手順1〜3で作ります。手順3に成功したら、そのまま第9章へ進みます。

## 1. 用意する環境を確認する

東京リージョン（`ap-northeast-1`）で、実習リソースを作成・削除できる学習用AWSアカウントとCloudShellを使います。既存のCognito PoolやGatewayは使いません。合成された利用者、App ClientとScope、コード版Runtime、非公開のS3バケット、OAuth資格情報プロバイダー、Gatewayとtarget、Lambda、実行ロール、専用ログを新しく作ります。Foundation Modelの呼び出しはありません。

認証情報や実データをファイルに貼り付けないでください。`state.json` のリソースIDは後片付け用です。作業が終わるまで、実習のフォルダーとCloudShellの端末を残します。

AWS利用料がかかる場合があります。CognitoのM2Mトークン発行、Runtimeのコンピューティング、Gateway、Lambda、S3、Secrets Manager、CloudWatch Logsが主な対象です。検証用の呼び出し6回とRuntime計10分相当を見込んだ概算は0.10〜0.15米ドル程度です。実際の料金はアカウントや実行量によります。想定を超えて再実行する前に、作成済みのリソースと追加料金を確認してください。 [Cognito料金](https://aws.amazon.com/cognito/pricing/) · [AgentCore料金](https://aws.amazon.com/bedrock/agentcore/pricing/)

## 2. 固定版を取得し、実行するコードをまとめる

東京リージョンのCloudShellで、以下のブロックをそのまま実行します。`COMMIT` には検証済みの配布版を指定してあります。このページのURLに含まれる番号に書き換えないでください。アーカイブ内のREADMEも含めて第9章で照合するため、取得したファイルは編集せず、操作の案内は引き続きこのページで読みます。

このブロックは `/tmp` に専用フォルダーを作り、教材を展開します。STSが返すアカウントIDとPythonのバージョンを表示してから、`sections/s07/l03/` へ移動します。すでに手順3を始めた方は、このブロックを再実行せず、手順3の完了・停止時の案内を確認してください。

```bash
COMMIT='947cbc7ffed6cdd91a3a519fc7db5b33443b12b5'
unset SOURCE_DIR WORK_DIR CLEANED_WORK_DIR
umask 077
if [[ "$COMMIT" =~ ^[0-9a-f]{40}$ ]] &&
   WORK_DIR=$(mktemp -d /tmp/u5-cog-s07-l03-i601-XXXXXX) &&
   mkdir "$WORK_DIR/source" &&
   curl --fail --location --silent --show-error \
     "https://codeload.github.com/toma1110/amazon-cognito-agent-authentication-hands-on/tar.gz/$COMMIT" \
     --output "$WORK_DIR/source.tar.gz" &&
   tar -xzf "$WORK_DIR/source.tar.gz" -C "$WORK_DIR/source" --strip-components=1 &&
   aws sts get-caller-identity --query Account --output text &&
   python3 --version &&
   cd "$WORK_DIR/source/sections/s07/l03"; then
  SOURCE_DIR=$PWD
  printf 'EXERCISE_SOURCE_READY=true\n'
else
  if [[ -n "${WORK_DIR:-}" ]]; then
    printf '取得を中断した一時フォルダーは %s です。\n' "$WORK_DIR" >&2
  fi
  unset SOURCE_DIR WORK_DIR
  printf '教材の取得を中止しました。コミットと直前の出力を確認してください。\n' >&2
fi
```

`EXERCISE_SOURCE_READY=true` が表示され、アカウントIDがAWSコンソールで選んだ学習用アカウントと一致し、リージョンが東京であることを確認します。一つでも確認できなければ、ここで止めてください。取得を中断した場合は、表示された一時フォルダーに途中までの教材が残ることがあります。まだAWSリソースは作られていません。失敗の原因を確認してから、このブロックを最初から実行して新しいフォルダーを使います。

次のブロックは書き換えず、そのまま実行します。「学習用アカウントID」と表示されたら、AWSコンソールで確認した12桁の数字だけを入力して Enter を押します。入力中は数字が画面に表示されません。コマンド履歴に番号を残さないため、コマンドには書き込まないでください。

Runtimeで使うPython 3.12用の依存関係と、CloudShellで操作に使うSDKを別々に用意します。

```bash
set +x
unset EXPECTED_ACCOUNT
if IFS= read -r -s -p '学習用アカウントID（12桁）を入力してください。' EXPECTED_ACCOUNT &&
   [[ "$EXPECTED_ACCOUNT" =~ ^[0-9]{12}$ ]]; then
  printf '\n'
  export EXPECTED_ACCOUNT
  export AWS_REGION=ap-northeast-1 AWS_DEFAULT_REGION=ap-northeast-1
  (
    set -euo pipefail
    : "${SOURCE_DIR:?先に教材を取得してください}" "${WORK_DIR:?作業フォルダーを準備してください}"
    cd "$SOURCE_DIR"
    python3 -m venv "$WORK_DIR/cli"
    "$WORK_DIR/cli/bin/python" -m pip --no-cache-dir install -r requirements.txt 'uv==0.11.19'
    UV_CACHE_DIR="$WORK_DIR/uv-cache" "$WORK_DIR/cli/bin/uv" pip install \
      --python-platform aarch64-manylinux2014 --python-version 3.12 \
      --only-binary ':all:' --require-hashes --target "$WORK_DIR/deps" -r runtime-deps.lock
    "$WORK_DIR/cli/bin/python" package_runtime.py "$WORK_DIR/deps" "$WORK_DIR/runtime.zip"
  )
else
  unset EXPECTED_ACCOUNT
  printf '\n入力を中止しました。学習用アカウントIDの12桁の数字を確認し、このブロックをもう一度実行してください。\n' >&2
fi
```

パッケージ作成時に `RUNTIME_CODE_ZIP_SHA256` が表示されます。今回作成したZIPを識別するため、表示された値を控えます。CloudShellのホーム領域に空きが少ないときも、依存関係とZIPの保存先にはここで作った `/tmp` の専用ディレクトリを使います。

## 3. 専用環境を作成する

`RUNTIME_CODE_ZIP_SHA256` が表示されたら、同じCloudShellで次のコマンドを1回実行します。

```sh
"$WORK_DIR/cli/bin/python" "$SOURCE_DIR/integrated_runner.py" \
  --account "$EXPECTED_ACCOUNT" --work-dir "$WORK_DIR" \
  --code-zip "$WORK_DIR/runtime.zip" provision
```

RuntimeとDEFAULTエンドポイントの準備には数分かかることがあります。コマンドが終了してから、最後の表示を確認します。

- **準備完了**　`DEDICATED_INTEGRATED_ENVIRONMENT_PROVISIONED=true` が出たら、第38講では手順4へ進みます。第9章の準備中なら手順4・5を実行せず、同じ端末、作業フォルダー、`state.json` を引き継ぎます。
- **準備が途中で停止**　`INTEGRATED_EXERCISE_STOPPED=RuntimeError` は複数の原因で出ます。これだけではLambdaの実行ロールの反映待ちかどうかを判断できません。完了表示がなければ `resume` や `provision` を試さず、手順4も飛ばします。同じ実行の `state.json` があれば手順5で片付けます。見つからない場合は作業フォルダーを残し、学習環境の管理者に作成状況の確認を依頼してください。

## 4. 許可された要求と拒否された要求を比べる

第38講でのみ、次を1回実行します。最後の比較で、専用GatewayロールからLambdaを呼ぶ許可を外すため、この環境は第9章に流用しません。

```sh
"$WORK_DIR/cli/bin/python" "$SOURCE_DIR/integrated_runner.py" \
  --account "$EXPECTED_ACCOUNT" --work-dir "$WORK_DIR" test
```

画面と `$WORK_DIR/outcomes.json` では結果の順番が違います。**表の1列目のキーで照合**してください。たとえば、保存ファイルの先頭にある `gateway_m2m_access` は、表の2行目のM2M用の結果です。

`http_status` は直接呼んだ相手の応答です。Runtime経由でGatewayまで進むと、さらに `gateway_http_status` が記録されます。MCPの応答があるときは、エラーの有無をGatewayの直接呼び出しでは `mcp_is_error`、Runtime経由では `gateway_mcp_error` で確認します。`fixture_marker_observed=true` は、架空の更新状況を示す目印 `S07_OK` が見つかったという意味です。

| 結果のキーと試した要求 | 東京で観測したHTTP状態 | ツール結果 |
| --- | --- | --- |
| `gateway_user_access`<br>利用者用アクセストークンでGatewayを直接呼ぶ | Gateway 403 | 入口で拒否、目印なし |
| `gateway_m2m_access`<br>M2M用アクセストークンでGatewayを直接呼ぶ | Gateway 200 | 成功、目印あり |
| `runtime_user_access`<br>利用者用アクセストークンでRuntimeを呼ぶ | Runtime 200、Gateway 200 | 成功、目印あり |
| `runtime_user_id_token`<br>同じ利用者のIDトークンでRuntimeを呼ぶ | Runtime 401 | 目印なし |
| `runtime_m2m_access`<br>M2M用アクセストークンでRuntimeを呼ぶ | Runtime 401 | 目印なし |
| `runtime_after_gateway_lambda_permission_removed`<br>GatewayロールのLambda呼び出し許可を外し、利用者用アクセストークンでRuntimeを呼ぶ | Runtime 200、Gateway 200 | MCPツールのエラー、目印なし |

**表の1行目と3行目**は同じ利用者用アクセストークンです。RuntimeはAgentCore Identityに `M2M` と `faq/status.read` を指定し、別のトークンでGatewayを呼びます。**3行目と6行目**ではHTTPはどちらも200ですが、権限を外した後は `gateway_mcp_error=true` で目印がありません。Runtimeの入口で止まった4・5行目からは、GatewayやLambdaの状態を判断できません。

`INTEGRATED_CASE_OUTCOMES_MATCHED=true` は6件が判定条件を満たしたという意味です。表の1・4・5行目は401と403のどちらも拒否として判定します。各キーで実際の数字を確認しましょう。HTTPの数字だけでは、どのJWT条件で拒否されたかまでは分かりません。`IAM_NEGATIVE_SKIPPED_WITHOUT_POSITIVE_BASELINES=true` なら、前提となる成功を確認できず6行目の比較を省略しています。権限を外して拒否された証拠にはなりません。不一致や途中停止でも、同じ環境で `test` を繰り返さず、手順5へ進みます。

## 5. 後片付けをする

第38講の実習が終わったときや、手順3で環境の作成が途中で止まったときに実行します。作成時のアカウント、東京リージョン、同じ端末の `WORK_DIR` と `SOURCE_DIR`、その回の `state.json` を確認してから進めます。

```bash
unset CLEANED_WORK_DIR
if cleanup_output=$("$WORK_DIR/cli/bin/python" "$SOURCE_DIR/integrated_runner.py" \
  --account "$EXPECTED_ACCOUNT" --work-dir "$WORK_DIR" cleanup); then
  printf '%s\n' "$cleanup_output"
  if grep -Fxq 'DEDICATED_AWS_CLEANUP_FINISHED=true' <<<"$cleanup_output"; then
    CLEANED_WORK_DIR="$WORK_DIR"
  fi
else
  printf '%s\n' "$cleanup_output" >&2
fi
unset cleanup_output
if [[ -z "${CLEANED_WORK_DIR:-}" ]]; then
  echo '片付けの完了を確認できません。作業フォルダーを残してください。' >&2
fi
```

DEFAULTエンドポイントはRuntime本体とともに削除されます。上のブロックは終了コードが0で、かつ `DEDICATED_AWS_CLEANUP_FINISHED=true` が表示されたときだけ、片付けが済んだ場所を `CLEANED_WORK_DIR` に記録します。完了を確認できなければ次の削除コマンドへ進みません。削除中なら完了を待ち、エラーが残る場合は同じ実行の状態ファイルを保持し、対象と原因を確認してから同じ場所で `cleanup` を再開します。

後片付けの完了後、必要に応じて識別子を含まない `outcomes.json` の結果だけを保存します。次のコマンドは今回作った `/tmp` のフォルダーだけを対象とします。

```sh
cd /tmp
python3 - "${WORK_DIR:-}" "${CLEANED_WORK_DIR:-}" "${SOURCE_DIR:-}" <<'PY'
import os
import re
import shutil
import sys
from pathlib import Path

path = Path(sys.argv[1])
if (not sys.argv[1] or sys.argv[1] != sys.argv[2]
        or path.resolve(strict=True) != path or path.parent != Path('/tmp')
        or not re.fullmatch(r'u5-cog-s07-l03-i601-[a-zA-Z0-9]{6}', path.name)
        or Path(sys.argv[3]).resolve(strict=True) != path / 'source/sections/s07/l03'
        or not (path / 'state.json').is_file()
        or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077):
    raise SystemExit('今回作成した専用フォルダーを指定してください')
shutil.rmtree(path)
PY
```

一時フォルダーの削除を確認してから、使用したCloudShellの端末を閉じます。

## 仕様を確認する

- [RuntimeのJWT認証](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-oauth.html)
- [AgentCore IdentityでOAuth 2.0アクセストークンを取得する](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/identity-authentication.html)
- [Pythonコードの直接デプロイ](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-get-started-code-deploy-python.html)
