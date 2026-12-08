# CognitoとAgentCoreの認証・認可を境界ごとに確かめる

この実習では、架空の更新状況を返すLambdaを一つだけ用意します。利用者はCognitoから取得したアクセストークンでAgentCore Runtimeを呼びます。Runtimeは専用のワークロードIDを使い、AgentCore IdentityからGateway向けのM2Mアクセストークンを取得します。Gatewayはそのトークンを確認し、自身の実行ロールでLambdaを呼び出します。

| 境界 | 確かめる条件 |
| --- | --- |
| 利用者 → Runtime | 専用の利用者用App Client、`faq/agent.invoke`、`token_use=access` |
| Runtime → Gateway | 専用OAuth資格情報プロバイダーのM2M、M2M用App Client、`faq/status.read` |
| Gateway → Lambda | 専用Gatewayロールが対象のLambdaを呼べるIAM権限 |

## 1. 用意する環境を確認する

東京リージョン（`ap-northeast-1`）で、実習リソースを作成・削除できる学習用AWSアカウントとCloudShellを使います。既存のCognito PoolやGatewayは使いません。合成された利用者、App ClientとScope、コード版Runtime、非公開のS3バケット、OAuth資格情報プロバイダー、Gatewayとtarget、Lambda、実行ロール、専用ログを新しく作ります。Foundation Modelの呼び出しはありません。

認証情報や実データをファイルに貼り付けないでください。`state.json` のリソースIDは後片付け用です。作業が終わるまで、実習のフォルダーとCloudShellの端末を残します。

AWS利用料がかかる場合があります。CognitoのM2Mトークン発行、Runtimeのコンピューティング、Gateway、Lambda、S3、Secrets Manager、CloudWatch Logsが主な対象です。検証用の呼び出し6回とRuntime計10分相当を見込んだ概算は0.10〜0.15米ドル程度です。実際の料金はアカウントや実行量によります。想定を超えて再実行する前に、作成済みのリソースと追加料金を確認してください。 [Cognito料金](https://aws.amazon.com/cognito/pricing/) · [AgentCore料金](https://aws.amazon.com/bedrock/agentcore/pricing/)

## 2. 固定版を取得し、実行するコードをまとめる

講義から案内されたコミットのアーカイブをCloudShellの専用一時フォルダーに取得し、`sections/s07/l03/` に移動します。`COMMIT` に講義から案内された40桁のコミットを設定してから実行してください。AWSコンソールで選択した学習アカウントと東京リージョンを確認し、STSで表示されるアカウントが一致することを確かめます。

```bash
COMMIT='<案内された40桁のコミット>'
unset SOURCE_DIR WORK_DIR
umask 077
if [[ "$COMMIT" =~ ^[0-9a-f]{40}$ ]] &&
   WORK_DIR=$(mktemp -d /tmp/u5-cog-s07-l03-i601-XXXXXX) &&
   mkdir "$WORK_DIR/source" &&
   curl --fail --location --silent --show-error \
     "https://codeload.github.com/toma1110/amazon-cognito-agent-authentication-hands-on/tar.gz/$COMMIT" \
     --output "$WORK_DIR/source.tar.gz" &&
   tar -xzf "$WORK_DIR/source.tar.gz" -C "$WORK_DIR/source" --strip-components=1 &&
   cd "$WORK_DIR/source/sections/s07/l03" &&
   aws sts get-caller-identity --query Account --output text &&
   python3 --version; then
  SOURCE_DIR=$PWD
  printf 'EXERCISE_SOURCE_READY=true\n'
else
  unset SOURCE_DIR WORK_DIR
  printf '教材の取得を中止しました。コミットと直前の出力を確認してください。\n' >&2
fi
```

`EXERCISE_SOURCE_READY=true` が表示されたら、CloudShellで次を実行します。`EXPECTED_ACCOUNT` にはAWSコンソールで確認したアカウントIDを設定します。Runtime内で使うPython 3.12用の依存関係と、CloudShellで操作に使うSDKを別々に用意します。

```bash
export EXPECTED_ACCOUNT='<学習用アカウントの12桁のID>'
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
```

パッケージ作成時に `RUNTIME_CODE_ZIP_SHA256` が表示されます。確認に使ったZIPの値を記録します。CloudShellのホーム領域に空きが少ないときも、依存関係とZIPの保存先にはここで作った `/tmp` の専用ディレクトリを使います。

## 3. 専用環境を作成する

```sh
"$WORK_DIR/cli/bin/python" "$SOURCE_DIR/integrated_runner.py" \
  --account "$EXPECTED_ACCOUNT" --work-dir "$WORK_DIR" \
  --code-zip "$WORK_DIR/runtime.zip" provision
```

RuntimeおよびDEFAULTエンドポイントの準備には数分かかることがあります。Lambdaの実行ロール作成直後に `LAMBDA_EXECUTION_ROLE_NOT_ASSUMABLE` が出て、OAuthプロバイダーやGatewayの作成が始まっていない場合は、同じ作業ディレクトリとZIPで `provision` を `resume` に替えて続けます。GatewayやRuntimeの作成を始めた後で停止した場合は、同じディレクトリで手順5の `cleanup` を実行し、後片付けを確認してから新しい作業ディレクトリで再開します。

## 4. 許可された要求と拒否された要求を比べる

```sh
"$WORK_DIR/cli/bin/python" "$SOURCE_DIR/integrated_runner.py" \
  --account "$EXPECTED_ACCOUNT" --work-dir "$WORK_DIR" test
```

出力はHTTP状態とツール結果を分けて読みます。Runtime入口で止まった要求から、GatewayやLambdaの状態を判断することはできません。GatewayがHTTPで応答しても、MCPのツール結果にエラーが記録される場合があります。

東京リージョンの専用環境では、次の結果になりました。許可された呼び出しでは、架空の更新状況を示す `S07_OK` がツール結果に含まれます。スクリプトはその一致を `fixture_marker_observed` で表示します。

| 試した要求 | 観測したHTTP状態 | ツール結果 |
| --- | --- | --- |
| 利用者用アクセストークンでGatewayを直接呼ぶ | Gateway 403 | エラー、固定結果なし |
| M2M用アクセストークンでGatewayを直接呼ぶ | Gateway 200 | 成功、固定結果あり |
| 利用者用アクセストークンでRuntimeを呼ぶ | Runtime 200、Gateway 200 | 成功、固定結果あり |
| 同じ利用者のIDトークンでRuntimeを呼ぶ | Runtime 401 | 固定結果なし |
| M2M用アクセストークンでRuntimeを呼ぶ | Runtime 401 | 固定結果なし |
| 専用GatewayロールからLambdaへの許可を外し、利用者用アクセストークンでRuntimeを呼ぶ | Runtime 200、Gateway 200 | MCPツールのエラー、固定結果なし |

Runtimeの利用者用アクセストークンで成功した行と、同じトークンでGatewayを直接呼ぶと拒否された行を比べます。RuntimeのコードはAgentCore Identityに `M2M` と `faq/status.read` を指定して、Gateway用の別のトークンを受け取ります。最後の行では、同じ入口とGateway認証を使い、GatewayロールのLambda呼び出し許可だけを外しています。

## 5. 後片付けをする

成否にかかわらず、実習が終わったら同じアカウントと作業ディレクトリを指定します。

```sh
"$WORK_DIR/cli/bin/python" "$SOURCE_DIR/integrated_runner.py" \
  --account "$EXPECTED_ACCOUNT" --work-dir "$WORK_DIR" cleanup
```

既定のDEFAULTエンドポイントはRuntime本体の削除に伴って消えます。専用リソースの不在が確認できると `DEDICATED_AWS_CLEANUP_FINISHED=true` が表示されます。削除中の場合は同じ対象の終了を待ちます。エラーが残る場合は作業ディレクトリを残し、該当する専用リソースを確認してから `cleanup` を再開します。

後片付けの完了後、必要に応じて識別子を含まない `outcomes.json` の結果だけを保存します。次のコマンドは今回作った `/tmp` のフォルダーだけを対象とします。

```sh
cd /tmp
python3 - "$WORK_DIR" <<'PY'
import os
import shutil
import sys
from pathlib import Path

path = Path(sys.argv[1])
if (path.resolve(strict=True) != path or path.parent != Path('/tmp')
        or not path.name.startswith('u5-cog-s07-l03-i601-')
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
