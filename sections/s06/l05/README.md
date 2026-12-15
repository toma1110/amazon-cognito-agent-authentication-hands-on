# S06 L05: M2M tokenで更新状況を読む

この演習では、架空のFAQアプリの無人ジョブを想定し、同じCognito M2Mアクセストークンで `faq/status.read` が許可され、`faq/search` が拒否されることをローカルAPIで確認します。トークンの署名とclaimsを検証し、`sub` と `client_id`、設定したApp Client IDの比較結果を値を表示せずに出します。

## 実行範囲と費用

この演習専用に東京 `ap-northeast-1` の Lite User Pool、Resource Server `faq`、secret 付き `faq-job` App Client、Cognito 管理の HTTPS prefix domain を1組作ります。既存 Pool や利用者は変更しません。実データ、利用者のサインイン、callback、UI、外部 API、Lambda、AgentCore は使いません。

2026-12-08に確認した東京の公式価格では、成功した M2M token response は1回あたり **$0.00225**、App Client追加料金は **$0** です。正常実行では成功応答を1回だけ要求します。実費はBillingで別途確認してください。domainの作成は数分かかる場合があります。不要になった専用 Pool は必ず削除します。

## 前提

### 状態保存先を確認する（AWS CLI確認より先）

既定では状態fileをCloudShellのhomeへ保存します。homeが満杯の場合だけ、同じBash sessionでこの講義専用の一時directoryを作り、`UDEMY5_STATE_DIR`を全コマンドに使います。HOME自体は変更しません。

```bash
set -euo pipefail
set +x
if [[ -n "${UDEMY5_STATE_DIR:-}" ]]; then STATE_DIR="$UDEMY5_STATE_DIR"; else STATE_DIR="$HOME"; fi
STATE_DIR_REAL="$(realpath -e -- "$STATE_DIR")"
CURRENT_UID="$(id -u)"
if [[ "$STATE_DIR_REAL" != "$STATE_DIR" || ! -d "$STATE_DIR_REAL" || -L "$STATE_DIR" || "$(stat -c %u -- "$STATE_DIR_REAL")" != "$CURRENT_UID" ]]; then echo '状態保存先を確認できません。AWS操作を行わず停止します。'; exit 1; fi
if [[ -n "${UDEMY5_STATE_DIR:-}" ]]; then
  if [[ ! "$STATE_DIR_REAL" =~ ^/tmp/udemy5-state-s06-l05-[[:alnum:]]{6}$ || "$(stat -c %a -- "$STATE_DIR_REAL")" != 700 ]]; then echo '一時状態保存先の名前またはmodeが一致しません。停止します。'; exit 1; fi
elif [[ "$STATE_DIR_REAL" != "$(realpath -e -- "$HOME")" ]]; then echo '既定の保存先がCloudShell homeではありません。停止します。'; exit 1; fi
umask 077
WRITE_PROBE="$(mktemp "$STATE_DIR_REAL/.udemy5-write-probe-XXXXXX")" || { echo 'probeを作れません。AWS CLI確認前に停止します。'; exit 1; }
if ! dd if=/dev/zero bs=16384 count=1 status=none | tr '\0' X > "$WRITE_PROBE" || ! python3 -c 'import pathlib,sys; b=pathlib.Path(sys.argv[1]).read_bytes(); assert len(b)==16384 and b==b"X"*16384' "$WRITE_PROBE"; then rm -f -- "$WRITE_PROBE"; echo '状態保存先へ16 KiBを書き込めません。probeだけを削除し停止します。'; exit 1; fi
PROBE_REAL="$(realpath -e -- "$WRITE_PROBE")"
if [[ "$(dirname -- "$PROBE_REAL")" != "$STATE_DIR_REAL" || "$(stat -c %u -- "$PROBE_REAL")" != "$CURRENT_UID" ]]; then rm -f -- "$WRITE_PROBE"; echo 'probeの場所または所有者が一致しません。停止します。'; exit 1; fi
rm -- "$PROBE_REAL"
[[ ! -e "$PROBE_REAL" ]] || { echo 'probeを削除できません。停止します。'; exit 1; }
```

homeへのprobeが失敗した場合、失敗したprobeだけが消えたことを確認し、必要なら一度だけ次を実行します。`mktemp -d`は一意な講義専用名のmode 0700 directoryを作成します。

```bash
export UDEMY5_STATE_DIR="$(mktemp -d /tmp/udemy5-state-s06-l05-XXXXXX)"
stat -c '%a %u %n' -- "$UDEMY5_STATE_DIR"
```

表示された `/tmp/udemy5-state-s06-l05-` から始まるパスを、再開用に最後まで控えます。同じBashで上の事前確認をもう一度実行し、成功してからAWS CLIの確認へ進みます。一時保存先は現在のCloudShell環境にだけあります。片付けが終わるまでCloudShellを閉じないでください。

1. AWS IAM Identity Centerの既存セッションで指定された学習アカウントへログインし、ログイン済みコンソールから東京リージョンのCloudShell Bashを開きます。アクセスキー、`aws configure`、`aws sso login` は使いません。
2. account/roleの確認は画面上で行い、番号やARNをREADME、履歴、チャットへ貼りません。コマンドを実行する場合も、値を記録せず、指定アカウントと一致するかだけ確認します。
3. この手順はAWS CLI v2.42.0で確認しています。下の確認でCLIが `--issuer-configuration` を扱えることを確かめます。項目が見つからない場合はリソースを作成せず、AWS公式更新手順に従ってCLIを更新してからCloudShellを開き直します。User Poolの `IssuerConfiguration.Type` とDiscoveryのissuer/JWKSを照会できる権限も必要です。権限不足なら追加権限を自分で広げず、権限セット管理者へ確認します。
4. 下のブロックで、CloudShellの `/tmp` に専用のディレクトリを作り、固定版の3ファイルを取得します。取得後の確認と演習コマンドは、そのディレクトリで実行します。CloudShellのホームは容量が限られるため、venvと実行時の一時ファイルは引き続き `/tmp` に置きます。

#### 固定版の演習ファイルを取得する

次のブロックは、演習手順を更新した固定版から、手順書、プログラム、ライブラリ一覧を取得します。すでにこの版の3ファイルを取得した方は、取得先でCLIの確認へ進んでください。取得に失敗したときは演習へ進まず、このブロックだけをもう一度実行してください。失敗してもCloudShellのセッションは終了しません。

```bash
get_udemy5_s06_materials() {
  local materials_dir base_url
  materials_dir="$(mktemp -d /tmp/udemy5-s06-materials-XXXXXX)" || { echo '一時ディレクトリを作成できません。'; return 1; }
  chmod 700 "$materials_dir" || { echo '一時ディレクトリを保護できません。'; return 1; }
  base_url='https://raw.githubusercontent.com/toma1110/amazon-cognito-agent-authentication-hands-on/cc213e9c1575482b0f0905f57d76919b9e5a0157/sections/s06/l05'
  curl -q --fail --show-error --silent --location --proto '=https' --tlsv1.2 --no-netrc "$base_url/README.md" --output "$materials_dir/README.md" || { echo 'README.mdを取得できません。'; return 1; }
  curl -q --fail --show-error --silent --location --proto '=https' --tlsv1.2 --no-netrc "$base_url/exercise.py" --output "$materials_dir/exercise.py" || { echo 'exercise.pyを取得できません。'; return 1; }
  curl -q --fail --show-error --silent --location --proto '=https' --tlsv1.2 --no-netrc "$base_url/requirements.txt" --output "$materials_dir/requirements.txt" || { echo 'requirements.txtを取得できません。'; return 1; }
  cd -- "$materials_dir" || { echo '取得先へ移動できません。'; return 1; }
}
if get_udemy5_s06_materials; then
  printf '固定版の3ファイルを取得しました: %s\n' "$PWD"
else
  echo '演習を開始せず、この取得ブロックだけを再実行してください。CloudShellのセッションはそのまま使えます。'
fi
unset -f get_udemy5_s06_materials
```

まずCloudShellでCLIの確認をします。

```bash
aws --version
aws cognito-idp create-user-pool --generate-cli-skeleton input | python3 -c 'import json,sys; assert "IssuerConfiguration" in json.load(sys.stdin); print("IssuerConfiguration support=present")'
```

配布ファイルが検証時と同じか、取得した一時ディレクトリで確認します。

```bash
sha256sum exercise.py requirements.txt
```

`exercise.py` は `C593F68463FACB5870466F8C6DDA9BC07719646D8A6AF71CC0B58772A8ACD369`、`requirements.txt` は `50DC37AFC4AAABA19F61AD74EB67E66EC3045D631CC8024A54C0F3025301B0F5` と一致することを確認します。一致しない場合は演習を始めず、同じ版の教材ファイルを取得してください。`requirements.txt` は `PyJWT==2.15.1` と `cryptography==51.0.1` を固定しています。

## 1. 専用Poolの作成

この実習では**新しい専用Pool**を1つだけ作ります。同じセッションで上から進め、既存の `udemy5-s06-l05-*.env` が見つかった場合は、新規作成せず「中断・削除」を先に行います。`set -x` は使いません。

```bash
set -euo pipefail
set +x
REGION='ap-northeast-1'
if compgen -G "$STATE_DIR_REAL/udemy5-s06-l05-*.env" >/dev/null || { [[ -n "${UDEMY5_STATE_DIR:-}" ]] && compgen -G "$HOME/udemy5-s06-l05-*.env" >/dev/null; }; then
  echo '既存の状態ファイルがあります。中断・削除の手順で所有対象を照合してください。'
  exit 1
fi
TAG="$(date -u +%Y%m%d%H%M%S)-${RANDOM}"
POOL_NAME="udemy5-s06-l05-${TAG}"
DOMAIN_PREFIX="u5s06-${TAG}"
DOMAIN_HOST="${DOMAIN_PREFIX}.auth.${REGION}.amazoncognito.com"
POOL_ID=''
CLIENT_ID=''
CLIENT_SECRET=''
STATE_FILE="$STATE_DIR_REAL/udemy5-s06-l05-${TAG}.env"
umask 077
save_state() {
  STATE_TMP="$(mktemp "$STATE_DIR_REAL/.udemy5-s06-state-${TAG}.XXXXXX")" || return 1
  if ! cat >"$STATE_TMP" <<EOF
REGION='$REGION'
TAG='$TAG'
STATE_DIR='$STATE_DIR_REAL'
WORK_DIR='$WORK_DIR'
POOL_NAME='$POOL_NAME'
POOL_ID='$POOL_ID'
DOMAIN_PREFIX='$DOMAIN_PREFIX'
DOMAIN_HOST='$DOMAIN_HOST'
CLIENT_ID='$CLIENT_ID'
EOF
  then rm -f -- "$STATE_TMP"; return 1; fi
  if ! chmod 600 "$STATE_TMP" || ! mv -f -- "$STATE_TMP" "$STATE_FILE"; then rm -f -- "$STATE_TMP"; return 1; fi
}
```

認証ドメインの接頭辞を照会します。未使用を示す `None` が返ったときだけ、状態を保存してから専用のUser Poolを作ります。 保存するのは片付けに必要な識別子と作業場所だけです。シークレットやトークン、アカウント番号、ARNは保存しません。

- **「作成前に停止」と表示された場合**は、今回の状態ファイルはまだありません。接頭辞が使用中なら別の名前が必要です。照会や保存に失敗した場合は、原因を解消してください。新しいBashで保存先とアカウントを確認し、上のTAGを作るブロックからやり直すと、新しい接頭辞が決まります。
- **すでに状態ファイルがある場合や、作成要求を送ったか分からない場合**は、やり直さず「4. 中断・削除」に進んでください。Pool IDが空でも、ファイルは削除しないでください。

```bash
if [[ -e "$STATE_FILE" || -L "$STATE_FILE" ]]; then
  echo '今回の状態ファイルがあります。作成を繰り返さず、片付けの手順で確認してください。'
  exit 1
fi
if ! DOMAIN_OWNER="$(aws cognito-idp describe-user-pool-domain --region "$REGION" --domain "$DOMAIN_PREFIX" --query 'DomainDescription.UserPoolId' --output text)" || [[ -z "$DOMAIN_OWNER" ]]; then
  echo '作成前に停止しました。接頭辞の空きを確認できません。照会結果を確認してください。'
  exit 1
fi
if [[ "$DOMAIN_OWNER" != 'None' ]]; then
  echo '作成前に停止しました。この接頭辞は使用中です。'
  exit 1
fi
WORK_DIR="$(mktemp -d "/tmp/udemy5-s06-l05-${TAG}.XXXXXX")"
if ! save_state; then
  rmdir -- "$WORK_DIR" || echo '作業用フォルダが残っています。中身を確認してください。'
  echo '作成前に停止しました。状態を保存できません。保存先の容量と書き込み権限を確認してください。'
  exit 1
fi
POOL_ID="$(aws cognito-idp create-user-pool --region "$REGION" --pool-name "$POOL_NAME" --user-pool-tier LITE --deletion-protection INACTIVE --user-pool-tags "Purpose=udemy5-s06-l05,RunTag=$TAG" --issuer-configuration Type=ORIGINAL --query 'UserPool.Id' --output text)"
save_state
aws cognito-idp describe-user-pool --region "$REGION" --user-pool-id "$POOL_ID" --query 'UserPool.{Id:Id,Name:Name,Tier:UserPoolTier,RunTag:UserPoolTags.RunTag,DeletionProtection:DeletionProtection}' --output table
```

表示値が直前に作ったPool名・ID・Lite・RunTag・削除保護無効と一致することを確認します。Resource Server、scope、domain、client作成はこの `POOL_ID` を毎回指定します。別Pool IDを使いません。

```bash
aws cognito-idp create-resource-server --region "$REGION" --user-pool-id "$POOL_ID" --identifier faq --name 'FAQ API fictional' --scopes ScopeName=status.read,ScopeDescription='Read fictional update status' ScopeName=search,ScopeDescription='Search fictional FAQs'
aws cognito-idp create-user-pool-domain --region "$REGION" --user-pool-id "$POOL_ID" --domain "$DOMAIN_PREFIX" --managed-login-version 1
```

`CREATING` の間は作成コマンドを再実行せず、最大5分まで状態を照会します。Ownerが専用 `POOL_ID` と一致し、Statusが `ACTIVE` になった場合だけ次へ進みます。別PoolのOwner、照会エラー、5分以内にACTIVEにならない場合は停止します。

```bash
aws cognito-idp describe-user-pool-domain --region "$REGION" --domain "$DOMAIN_PREFIX" --query 'DomainDescription.{Status:Status,UserPoolId:UserPoolId,ManagedLoginVersion:ManagedLoginVersion}' --output table
```

```bash
DOMAIN_STATUS=''
DOMAIN_OWNER=''
for attempt in {1..30}; do
  read -r DOMAIN_STATUS DOMAIN_OWNER < <(aws cognito-idp describe-user-pool-domain \
    --region "$REGION" --domain "$DOMAIN_PREFIX" \
    --query 'DomainDescription.[Status,UserPoolId]' --output text)
  if [[ "$DOMAIN_OWNER" != "$POOL_ID" ]]; then
    echo 'Domain owner does not match the dedicated Pool; stop.'
    exit 1
  fi
  [[ "$DOMAIN_STATUS" == 'ACTIVE' ]] && break
  [[ "$DOMAIN_STATUS" == 'CREATING' ]] || { echo 'Unexpected domain state; stop.'; exit 1; }
  sleep 10
done
if [[ "$DOMAIN_STATUS" != 'ACTIVE' || "$DOMAIN_OWNER" != "$POOL_ID" ]]; then
  echo 'Domain did not become ACTIVE within 5 minutes; stop without recreating it.'
  exit 1
fi
echo 'DOMAIN_STATUS=ACTIVE DOMAIN_OWNER_MATCH=true'
```

prefix domain hostnameはauthorization/token endpoint用です。OIDC issuerとして使わず、実際のPoolの `IssuerConfiguration` とDiscoveryからissuer/JWKSを確認します。

`faq-job` はsecret付き、`client_credentials` のみ、許可Scopeは `faq/status.read` のみです。作成時の出力にはClient IDだけを受け取り、Client Secretは出力・保存しません。演習実行時にAWSから取得してstdinへ渡します。

```bash
CLIENT_ID="$(aws cognito-idp create-user-pool-client --region "$REGION" --user-pool-id "$POOL_ID" --client-name faq-job --generate-secret --access-token-validity 5 --token-validity-units AccessToken=minutes --allowed-o-auth-flows client_credentials --allowed-o-auth-scopes faq/status.read --allowed-o-auth-flows-user-pool-client --query 'UserPoolClient.ClientId' --output text)"
save_state
```

Client Secretを作成コマンドの出力やstate fileへ含めません。演習実行時に対象Clientから取得してメモリ内だけで使います。CloudShellを閉じても、同じClientのsecretは後でDescribeから取得できます。clientを再作成する前に、必ず現在の状態を照合して正規のcleanupを行います。

## 2. issuerとDiscoveryの確認

Issuerはprefix domain hostnameから作りません。Poolの `IssuerConfiguration.Type` とregion/Pool IDから候補を組み立て、実際のDiscovery応答の `issuer` と完全一致を確認します。`ORIGINAL` は `https://cognito-idp.<region>.amazonaws.com/<pool-id>`、`UPDATED` は `https://issuer-cognito-idp.<region>.amazonaws.com/<pool-id>` です。不明なTypeや不一致は停止します。

```bash
ISSUER_TYPE="$(aws cognito-idp describe-user-pool --region "$REGION" --user-pool-id "$POOL_ID" --query 'UserPool.IssuerConfiguration.Type' --output text)"
case "$ISSUER_TYPE" in
  ORIGINAL) ISSUER="https://cognito-idp.${REGION}.amazonaws.com/${POOL_ID}" ;;
  UPDATED) ISSUER="https://issuer-cognito-idp.${REGION}.amazonaws.com/${POOL_ID}" ;;
  None|'')
    echo 'IssuerConfiguration.Typeを取得できません。トークン取得へ進みません。CloudShellを開き直し、Step 4のcleanupで専用Poolとdomainの削除を確認してください。'
    echo 'cleanup完了後にAWS CLIを更新し、CloudShellを開き直してStep 1から再実行します。User Poolのissuer設定は変更しません。'
    exit 1 ;;
  *) echo '未知のissuer typeです。停止します。'; exit 1 ;;
esac
DISCOVERY_URL="${ISSUER}/.well-known/openid-configuration"
EXPECTED_JWKS_URI="${ISSUER}/.well-known/jwks.json"
```

PythonでDiscoveryをHTTPS取得し、少なくとも `issuer == ISSUER` と `jwks_uri == EXPECTED_JWKS_URI` を照合します。token endpointは `https://<DOMAIN_HOST>/oauth2/token` であり、Discoveryの `token_endpoint` と完全一致することも確認します。この比較は配布された `exercise.py` が実施します。`--token-endpoint` に渡す値はDiscoveryから表示せずに変数へ読み込みます。

User Pool作成時に `Type=ORIGINAL` を明示します。それでもTypeが取得できない場合は推測で進まず、上のメッセージどおりStep 4で作成済みリソースの削除を確認してからCLIを更新します。AWS公式の更新手順は[CLIインストールガイド](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html)と[CloudShellのユーザー領域へのインストール手順](https://docs.aws.amazon.com/cloudshell/latest/userguide/vm-specs.html)を参照してください。更新後はCloudShellを開き直し、Step 1からやり直します。Issuer/APIの権限エラーなら権限セット管理者へ確認します。

```bash
TOKEN_ENDPOINT="$(python3 - "$DISCOVERY_URL" <<'PY'
import json, sys
from urllib.request import ProxyHandler, build_opener
opener = build_opener(ProxyHandler({}))
with opener.open(sys.argv[1], timeout=15) as response:
    discovery = json.load(response)
print(discovery['token_endpoint'])
PY
)"
```

## 3. 固定依存と1回の検証

```bash
python3 -m venv "$WORK_DIR/venv"
"$WORK_DIR/venv/bin/python" -m pip install --disable-pip-version-check --no-cache-dir --requirement requirements.txt
```

venvは `/tmp` 内だけに作ります。Secretは成功トークン要求1回にだけ使われます。次の関数は対象ClientのSecretをAWS API応答からshell内のlocal変数にだけ取得し、Pythonのstdinへ渡した後すぐ消去します。Secretを表示、引数化、環境変数化、ファイル保存しません。取得した一時ディレクトリ内で実行してください。

```bash
run_verification() {
  local secret run_status=0
  secret="$(aws cognito-idp describe-user-pool-client --region "$REGION" --user-pool-id "$POOL_ID" --client-id "$CLIENT_ID" --query 'UserPoolClient.ClientSecret' --output text)" || return $?
  if [[ -z "$secret" || "$secret" == 'None' ]]; then
    echo 'Client Secret was not returned; stop and inspect the dedicated Client.'
    unset secret
    return 1
  fi
  printf '%s\n' "$secret" | "$WORK_DIR/venv/bin/python" exercise.py \
    --pool-id "$POOL_ID" --issuer-type "$ISSUER_TYPE" \
    --client-id "$CLIENT_ID" --domain-host "$DOMAIN_HOST" \
    --token-endpoint "$TOKEN_ENDPOINT" \
    --jwks-uri "$EXPECTED_JWKS_URI" || run_status=$?
  unset secret
  return "$run_status"
}
set +e
run_verification
run_status=$?
set -e
if [[ "$run_status" -ne 0 ]]; then
  printf '検証を完了できませんでした（終了コード %s）。再実行せず、手順4「中断・削除」に進んでください。\n' "$run_status"
  if [[ $- != *i* ]]; then exit "$run_status"; fi
fi
```

コードはHTTPSの `/oauth2/token` に `Authorization: Basic Base64(client_id:client_secret)` を付け、form bodyに `grant_type=client_credentials`、`client_id`、`scope=faq/status.read` を送ります。Basic headerにもApp Client IDが含まれます。トークンを表示せずに署名と各項目を検証します。続けて、無人ジョブを表す `sub` と `client_id` が一致することを確かめてから、同じトークンで2つのAPIを呼びます。

**成功時の出力は次の6行です。** 署名とトークンの検証、主体とアプリの照合がいずれも `true` で、更新状況の参照は200、FAQ検索は403になることを確認します。

```text
token_signature_and_claims_valid=true
sub_equals_client_id=true
client_id_matches_configured_app_client=true
status_route_http=200
faq_search_route_http=403
token_or_secret_printed=false
```

- **検索の403は期待どおりです。** このジョブには更新状況を読む `faq/status.read` だけを許可しました。検索に必要な `faq/search` は含まれていません。
- **`sub_equals_client_id=false` と表示された場合**は、主体を表す `sub` がないか、`client_id` と一致していません。ここで処理が止まるため、2つのHTTPステータスは表示されません。
- **6行がそろわない場合や値が異なる場合**は成功とみなさず、トークンを取り直さないでください。表示された比較結果やステータスだけを確認します。IDの値、シークレット、トークンを画面・ログ・チャットにコピーしないでください。

結果にかかわらず、次の「4. 中断・削除」で専用環境を片付けます。

アプリはOSが選ぶ空きportで `127.0.0.1` だけにHTTP serverをbindします。外向き通信にはproxyを使わず、HTTP redirectを拒否します。tokenはメモリ内に置き、同一processからループバックの2 routeへ渡し、終了時にserverを閉じます。PC外へportを公開したり、秘密を含むshell traceを有効にしたりしません。

## 4. 中断・削除

演習が終わったときも、途中で止まったときも、まずこの節の最初から片付けます。前回と同じ学習用アカウントと東京リージョンであることを確認し、通常のCloudShellを使ってください。演習をやり直す場合は、片付けが完了してから準備に戻ります。

**CloudShellを開き直した場合**は、[ホームの外にある一時ファイルが消えていることがあります](https://docs.aws.amazon.com/cloudshell/latest/userguide/limits.html)。

- **状態ファイルが残り、作業ディレクトリだけが消えたとき**は、そのまま下の手順を進めます。作業ディレクトリや仮想環境を作り直す必要はありません。状態ファイルを使って専用プールとドメインを照合し、残っていれば片付けます。
- **状態ファイルやその保存先も見つからないとき**は、削除や再作成をせずに止めてください。特に一時保存先を使った場合は、状態ファイルも消えている可能性があります。AWSのリソースは残っていることがあるため、学習用アカウントの管理者に相談してください。

### 状態ファイルの保存先を選ぶ

- 同じBashを使っている方は、保存先を変更せず「状態ファイルの照合」へ進みます。
- 別のBashで片付けを再開し、ホームに保存した方は、`unset UDEMY5_STATE_DIR` を実行して「状態ファイルの照合」へ進みます。
- **別のBashで片付けを再開し、一時保存先を選んでいた方だけ**、次をまとめて貼り付けます。入力を求められたら、準備で控えた `/tmp/udemy5-state-s06-l05-` から始まるパスを最後まで入力してください。パスが分からない場合は先へ進みません。

```bash
{
  read -r -p '前回の一時保存先のパスを入力してください: ' UDEMY5_STATE_DIR || exit 1
  [[ "$UDEMY5_STATE_DIR" =~ ^/tmp/udemy5-state-s06-l05-[[:alnum:]]{6}$ ]] || { echo '一時保存先を確認できません。停止します。'; exit 1; }
  export UDEMY5_STATE_DIR
}
```

### 状態ファイルの照合

下のブロックは状態ファイルを読み取り専用で開きます。`source` や書き込みテストは使いません。状態ファイルが1件で、ファイル名と作業ディレクトリ名に同じ実行タグが入っていること、所有者と権限が正しいことを確認します。エラーが出たら、状態ファイルを残し、次のブロックへ進まずに保存先と実行回を確認してください。

```bash
set -euo pipefail
set +x
if [[ -n "${UDEMY5_STATE_DIR:-}" ]]; then STATE_DIR="$UDEMY5_STATE_DIR"; else STATE_DIR="$HOME"; fi
STATE_DIR_REAL="$(realpath -e -- "$STATE_DIR")"
if [[ "$STATE_DIR_REAL" != "$STATE_DIR" || -L "$STATE_DIR" || "$(stat -c %u -- "$STATE_DIR_REAL")" != "$(id -u)" ]]; then echo '状態保存先を確認できません。停止します。'; exit 1; fi
if [[ -n "${UDEMY5_STATE_DIR:-}" ]]; then [[ "$STATE_DIR_REAL" =~ ^/tmp/udemy5-state-s06-l05-[[:alnum:]]{6}$ && "$(stat -c %a -- "$STATE_DIR_REAL")" == 700 ]] || { echo '一時状態保存先を確認できません。停止します。'; exit 1; }; else [[ "$STATE_DIR_REAL" == "$(realpath -e -- "$HOME")" ]] || { echo 'home pathが一致しません。停止します。'; exit 1; }; fi
mapfile -t STATE_FILES < <(find "$STATE_DIR_REAL" -maxdepth 1 -type f -name 'udemy5-s06-l05-*.env' -print)
if [[ "${#STATE_FILES[@]}" -ne 1 ]]; then
  echo '状態fileが一意ではありません。停止します。'
  exit 1
fi
STATE_FILE="${STATE_FILES[0]}"
STATE_JSON="$(python3 - "$STATE_FILE" "$STATE_DIR_REAL" <<'PY'
import json, re, sys
from pathlib import Path
allowed_old = {'REGION','TAG','WORK_DIR','POOL_NAME','POOL_ID','DOMAIN_PREFIX','DOMAIN_HOST','CLIENT_ID'}
allowed = allowed_old | {'STATE_DIR'}
path = Path(sys.argv[1]).resolve()
state_dir = Path(sys.argv[2]).resolve(strict=True)
import os, stat
st = os.lstat(sys.argv[1])
if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or stat.S_IMODE(st.st_mode) != 0o600 or st.st_uid != os.geteuid():
    raise SystemExit('Unsafe state file owner or mode')
if path.parent != state_dir or not path.name.startswith('udemy5-s06-l05-') or path.suffix != '.env':
    raise SystemExit('Unexpected state file path')
state = {}
for line in path.read_text(encoding='utf-8').splitlines():
    match = re.fullmatch(r"([A-Z_]+)='([A-Za-z0-9_./:-]*)'", line)
    if not match or match.group(1) not in allowed or match.group(1) in state:
        raise SystemExit('Unexpected state file content')
    state[match.group(1)] = match.group(2)
if set(state) not in (allowed_old, allowed) or state['REGION'] != 'ap-northeast-1' or state.get('STATE_DIR', str(state_dir)) != str(state_dir):
    raise SystemExit('Incomplete or unexpected state')
if set(state) == allowed_old and state_dir != Path.home().resolve():
    raise SystemExit('Legacy state is recoverable from CloudShell home only')
state.setdefault('STATE_DIR', str(state_dir))
if not re.fullmatch(r'\d{14}-\d+', state['TAG']):
    raise SystemExit('Unexpected run tag')
if state['POOL_ID'] and not re.fullmatch(r'ap-northeast-1_[A-Za-z0-9]+', state['POOL_ID']):
    raise SystemExit('Unexpected Pool ID format')
if state['CLIENT_ID'] and not re.fullmatch(r'[A-Za-z0-9-]+', state['CLIENT_ID']):
    raise SystemExit('Unexpected App Client ID format')
run_name = 'udemy5-s06-l05-' + state['TAG']
if path.name != run_name + '.env':
    raise SystemExit('状態ファイル名と実行タグが一致しません。')
work = Path(state['WORK_DIR'])
if not re.fullmatch('/tmp/' + re.escape(run_name) + r'\.[A-Za-z0-9]{6}', state['WORK_DIR']):
    raise SystemExit('作業ディレクトリ名と実行タグが一致しません。')
work_missing = False
try:
    work_stat = os.lstat(state['WORK_DIR'])
except FileNotFoundError:
    work_missing = True
else:
    if not stat.S_ISDIR(work_stat.st_mode) or stat.S_ISLNK(work_stat.st_mode):
        raise SystemExit('今回の作業ディレクトリの種類が一致しません。')
    if work_stat.st_uid != os.geteuid() or stat.S_IMODE(work_stat.st_mode) != 0o700:
        raise SystemExit('作業ディレクトリの所有者または権限が一致しません。')
    if work.resolve(strict=True) != work:
        raise SystemExit('作業ディレクトリの実体パスが一致しません。')
if state['DOMAIN_PREFIX'] != 'u5s06-' + state['TAG']:
    raise SystemExit('Unexpected domain prefix')
if state['DOMAIN_HOST'] != state['DOMAIN_PREFIX'] + '.auth.ap-northeast-1.amazoncognito.com':
    raise SystemExit('Unexpected domain hostname')
if state['POOL_NAME'] != 'udemy5-s06-l05-' + state['TAG']:
    raise SystemExit('Unexpected Pool name')
state['_WORK_MISSING'] = 'true' if work_missing else 'false'
print(json.dumps(state))
PY
)"
REGION="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["REGION"])' <<<"$STATE_JSON")"
POOL_ID="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["POOL_ID"])' <<<"$STATE_JSON")"
CLIENT_ID="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["CLIENT_ID"])' <<<"$STATE_JSON")"
DOMAIN_PREFIX="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["DOMAIN_PREFIX"])' <<<"$STATE_JSON")"
POOL_NAME="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["POOL_NAME"])' <<<"$STATE_JSON")"
TAG="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["TAG"])' <<<"$STATE_JSON")"
STATE_DIR="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["STATE_DIR"])' <<<"$STATE_JSON")"
WORK_DIR="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["WORK_DIR"])' <<<"$STATE_JSON")"
WORK_DIR_MISSING="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["_WORK_MISSING"])' <<<"$STATE_JSON")"
unset STATE_JSON
POOL_ABSENT=false
if [[ "$WORK_DIR_MISSING" == true ]]; then
  echo '作業ディレクトリはすでにありません。状態ファイルを使い、次の手順でAWS側を照合してください。'
fi
```

中断がPoolやClientの作成前に起きる場合に備え、parserは空の `POOL_ID` と `CLIENT_ID` を許容します。`POOL_ID` が空なら、run名が完全一致する候補を探し、`Purpose`、`RunTag`、削除保護の一致を確認できた場合だけ対象にします。Poolが見つからない場合も、domain未登録を確認してからローカルファイルだけを片付けます。

次のブロックは削除前に対象Poolの所有を確認します。専用Poolが `ACTIVE` domainを所有する場合だけ削除要求を一度送り、`CREATING` 中は `ACTIVE` になるまで待ちます。すでに `DELETING` なら削除を再要求せず、`UserPoolId=None` になるまで照会します。domainが未登録なら削除を省略します。App ClientやResource Serverを個別に削除せず、所有を確認した専用Poolだけを削除します。

```bash
POOL_ABSENT=false
POOL_CANDIDATES=()
if [[ -z "$POOL_ID" ]]; then
  POOL_CANDIDATES_JSON="$(aws cognito-idp list-user-pools --region "$REGION" --max-results 60 --query "UserPools[?Name=='${POOL_NAME}'].Id" --output json)"
  POOL_CANDIDATES_TEXT="$(python3 -c 'import json,sys; sys.stdout.write("\n".join(json.load(sys.stdin)))' <<<"$POOL_CANDIDATES_JSON")"
  POOL_CANDIDATES=()
  if [[ -n "$POOL_CANDIDATES_TEXT" ]]; then
    mapfile -t POOL_CANDIDATES <<<"$POOL_CANDIDATES_TEXT"
  fi
  unset POOL_CANDIDATES_TEXT
  unset POOL_CANDIDATES_JSON
  if [[ "${#POOL_CANDIDATES[@]}" -gt 1 ]]; then
    echo 'Multiple exact-name Pool candidates; stop without deleting.'
    exit 1
  elif [[ "${#POOL_CANDIDATES[@]}" -eq 0 ]]; then
    DOMAIN_OWNER="$(aws cognito-idp describe-user-pool-domain --region "$REGION" --domain "$DOMAIN_PREFIX" --query 'DomainDescription.UserPoolId' --output text)"
    if [[ "$DOMAIN_OWNER" != 'None' ]]; then
      echo 'No exact-name Pool was found but domain ownership is not confirmed absent; stop.'
      exit 1
    fi
    POOL_ABSENT=true
    echo 'No dedicated Pool exists; domain owner is None. Only local temporary files remain.'
  else
    POOL_ID="${POOL_CANDIDATES[0]}"
  fi
fi

if [[ "$POOL_ABSENT" != true ]]; then
  if POOL_RESULT="$(aws cognito-idp describe-user-pool --region "$REGION" --user-pool-id "$POOL_ID" --query 'UserPool.{Id:Id,Name:Name,DeletionProtection:DeletionProtection,Tags:UserPoolTags}' --output json 2>&1)"; then
    VERIFIED_POOL_ID="$(python3 -c 'import json,sys; p=json.load(sys.stdin); assert p["Name"] == sys.argv[1] and p["Tags"].get("RunTag") == sys.argv[2] and p["Tags"].get("Purpose") == "udemy5-s06-l05" and p["DeletionProtection"] == "INACTIVE"; print(p["Id"])' "$POOL_NAME" "$TAG" <<<"$POOL_RESULT")"
    unset POOL_RESULT
    if [[ "$VERIFIED_POOL_ID" != "$POOL_ID" ]]; then
      echo 'Pool identity check failed; stop without deleting.'
      exit 1
    fi
    if [[ -n "$CLIENT_ID" ]]; then
      CLIENT_INFO="$(aws cognito-idp describe-user-pool-client --region "$REGION" --user-pool-id "$POOL_ID" --client-id "$CLIENT_ID" --query 'UserPoolClient.{ClientId:ClientId,ClientName:ClientName}' --output json)"
      python3 -c 'import json,sys; c=json.load(sys.stdin); assert c["ClientId"] == sys.argv[1] and c["ClientName"] == "faq-job"' "$CLIENT_ID" <<<"$CLIENT_INFO"
      unset CLIENT_INFO
    fi
  elif [[ "$POOL_RESULT" == *'(ResourceNotFoundException)'* ]]; then
    unset POOL_RESULT
    DOMAIN_OWNER="$(aws cognito-idp describe-user-pool-domain --region "$REGION" --domain "$DOMAIN_PREFIX" --query 'DomainDescription.UserPoolId' --output text)"
    if [[ "$DOMAIN_OWNER" != 'None' ]]; then
      echo 'Pool is absent but domain is not confirmed unregistered; stop.'
      exit 1
    fi
    POOL_ABSENT=true
  else
    unset POOL_RESULT
    echo 'Pool state could not be confirmed; stop without deleting.'
    exit 1
  fi
fi

if [[ "$POOL_ABSENT" != true ]]; then
  DOMAIN_OWNER="$(aws cognito-idp describe-user-pool-domain --region "$REGION" --domain "$DOMAIN_PREFIX" --query 'DomainDescription.UserPoolId' --output text)"
  if [[ "$DOMAIN_OWNER" == "$POOL_ID" ]]; then
    DOMAIN_STATUS="$(aws cognito-idp describe-user-pool-domain --region "$REGION" --domain "$DOMAIN_PREFIX" --query 'DomainDescription.Status' --output text)"
    if [[ "$DOMAIN_STATUS" == 'CREATING' ]]; then
      for attempt in {1..30}; do
        sleep 10
        DOMAIN_OWNER="$(aws cognito-idp describe-user-pool-domain --region "$REGION" --domain "$DOMAIN_PREFIX" --query 'DomainDescription.UserPoolId' --output text)"
        [[ "$DOMAIN_OWNER" == "$POOL_ID" ]] || { echo 'Domain owner changed unexpectedly; stop.'; exit 1; }
        DOMAIN_STATUS="$(aws cognito-idp describe-user-pool-domain --region "$REGION" --domain "$DOMAIN_PREFIX" --query 'DomainDescription.Status' --output text)"
        [[ "$DOMAIN_STATUS" == 'ACTIVE' ]] && break
        [[ "$DOMAIN_STATUS" == 'CREATING' ]] || { echo 'Unexpected domain state; stop.'; exit 1; }
      done
      if [[ "$DOMAIN_STATUS" != 'ACTIVE' ]]; then
        echo 'Domain is still CREATING; keep state and work directory, then retry Step 4 later.'
        exit 1
      fi
    fi
    if [[ "$DOMAIN_STATUS" == 'ACTIVE' ]]; then
      aws cognito-idp delete-user-pool-domain --region "$REGION" --user-pool-id "$POOL_ID" --domain "$DOMAIN_PREFIX"
    elif [[ "$DOMAIN_STATUS" != 'DELETING' ]]; then
      echo 'Domain is not ACTIVE or DELETING under the exact Pool; stop without deleting.'
      exit 1
    fi
  elif [[ "$DOMAIN_OWNER" != 'None' ]]; then
    echo 'Domain is owned by another Pool; stop without deleting.'
    exit 1
  fi

  if [[ "$DOMAIN_OWNER" != 'None' ]]; then
    DOMAIN_OWNER=''
    for attempt in {1..30}; do
      DOMAIN_OWNER="$(aws cognito-idp describe-user-pool-domain --region "$REGION" --domain "$DOMAIN_PREFIX" --query 'DomainDescription.UserPoolId' --output text)"
      [[ "$DOMAIN_OWNER" == 'None' ]] && break
      [[ "$DOMAIN_OWNER" == "$POOL_ID" ]] || { echo 'Domain owner changed unexpectedly; stop.'; exit 1; }
      sleep 10
    done
    if [[ "$DOMAIN_OWNER" != 'None' ]]; then
      echo 'Domain deletion is still pending; keep state and work directory for later read-only verification.'
      exit 1
    fi
  fi

  aws cognito-idp delete-user-pool --region "$REGION" --user-pool-id "$POOL_ID"
  POOL_ABSENT=false
  POOL_CHECK_ERROR=''
  for attempt in {1..30}; do
    if POOL_CHECK_ERROR="$(aws cognito-idp describe-user-pool --region "$REGION" --user-pool-id "$POOL_ID" 2>&1 >/dev/null)"; then
      sleep 10
    elif [[ "$POOL_CHECK_ERROR" == *'(ResourceNotFoundException)'* ]]; then
      POOL_ABSENT=true
      break
    else
      unset POOL_CHECK_ERROR
      echo '削除後のプールの状態を照会できません。状態ファイルを残し、アカウントと照会権限を確認してください。'
      exit 1
    fi
  done
  unset POOL_CHECK_ERROR
  if [[ "$POOL_ABSENT" != true ]]; then
    echo 'プールの削除をまだ確認できません。状態ファイルは残し、時間を置いて手順4から確認してください。'
    exit 1
  fi
fi
echo 'DOMAIN_STATUS=UNREGISTERED DOMAIN_OWNER_NONE=true DEDICATED_POOL_ABSENT=true'
```

上のブロックで `DOMAIN_STATUS=UNREGISTERED DOMAIN_OWNER_NONE=true DEDICATED_POOL_ABSENT=true` と表示され、検証プログラムも終了したことを確認してから実行します。今回の作業ディレクトリ（仮想環境を含む）が残っていれば状態ファイルと一緒に削除し、消えていれば状態ファイルだけを削除します。一時保存先を選んだ場合は、最後に空になった保存先も取り除きます。

削除の直前に、実行タグ、絶対パス、所有者、権限を再確認します。照合できない場合は削除せずに止めます。状態ファイルの中身を手で書き換えたり、確認を省いて削除したりしないでください。

```bash
set -euo pipefail
STATE_DIR_REAL="$(realpath -e -- "$STATE_DIR")"
STATE_FILE_REAL="$(realpath -e -- "$STATE_FILE")"
if [[ "$STATE_DIR_REAL" != "$STATE_DIR" || "$STATE_DIR" != "${UDEMY5_STATE_DIR:-$HOME}" || -L "$STATE_DIR" ||
      "$(stat -c %u -- "$STATE_DIR_REAL")" != "$(id -u)" ]]; then
  echo '状態ファイルの保存先を確認できません。削除せずに停止します。'
  exit 1
fi
if [[ ! "$TAG" =~ ^[0-9]{14}-[0-9]+$ || ! "$WORK_DIR" =~ ^"/tmp/udemy5-s06-l05-${TAG}."[a-zA-Z0-9]{6}$ ]]; then
  echo '今回の作業ディレクトリ名を確認できません。削除せずに停止します。'
  exit 1
fi
WORK_DIR_REAL=''
if [[ -e "$WORK_DIR" || -L "$WORK_DIR" ]]; then
  if [[ "$WORK_DIR_MISSING" == true ]]; then
    echo '照合時に失われていた作業ディレクトリが再出現しました。削除せず停止します。'
    exit 1
  fi
  WORK_DIR_REAL="$(realpath -e -- "$WORK_DIR")"
  if [[ "$WORK_DIR_REAL" != "$WORK_DIR" || ! -d "$WORK_DIR" || -L "$WORK_DIR" ||
        "$(stat -c %u -- "$WORK_DIR_REAL")" != "$(id -u)" || "$(stat -c %a -- "$WORK_DIR_REAL")" != 700 ]]; then
    echo '今回の作業ディレクトリを確認できません。削除せずに停止します。'
    exit 1
  fi
elif [[ "$WORK_DIR_MISSING" != true ]]; then
  echo '照合後に作業ディレクトリが失われました。削除せず停止します。'
  exit 1
fi
if [[ ! -f "$STATE_FILE" || "$STATE_FILE_REAL" != "$STATE_FILE" || "$(dirname -- "$STATE_FILE_REAL")" != "$STATE_DIR_REAL" || "$STATE_FILE_REAL" != "$STATE_DIR_REAL/udemy5-s06-l05-${TAG}.env" || -L "$STATE_FILE" || "$(stat -c %u -- "$STATE_FILE_REAL")" != "$(id -u)" || "$(stat -c %a -- "$STATE_FILE_REAL")" != 600 ]]; then
  echo 'Unexpected state file path; stop without deleting.'
  exit 1
fi
if [[ -n "${UDEMY5_STATE_DIR:-}" && ( ! "$STATE_DIR_REAL" =~ ^/tmp/udemy5-state-s06-l05-[[:alnum:]]{6}$ || "$(stat -c %a -- "$STATE_DIR_REAL")" != 700 ) ]]; then
  echo '一時保存先が一致しません。削除せずに停止します。'
  exit 1
fi
if ! grep -Fxq -- "TAG='$TAG'" "$STATE_FILE_REAL" || ! grep -Fxq -- "WORK_DIR='$WORK_DIR'" "$STATE_FILE_REAL"; then
  echo '状態ファイルと削除対象が一致しません。削除せずに停止します。'
  exit 1
fi
[[ "${POOL_ABSENT:-false}" == true ]] || { echo 'AWS上のPool不在が確認されていません。ローカルファイルを削除せず停止します。'; exit 1; }
if [[ -n "${UDEMY5_STATE_DIR:-}" ]]; then
  python3 - "$STATE_DIR_REAL" "$STATE_FILE_REAL" <<'PY'
import sys
from pathlib import Path
if list(Path(sys.argv[1]).iterdir()) != [Path(sys.argv[2])]:
    raise SystemExit('一時保存先に状態ファイル以外のものがあります。削除せずに停止します。')
PY
fi
printf 'Cleanup targets verified: %s and %s\n' "${WORK_DIR_REAL:-already absent}" "$STATE_FILE_REAL"
if [[ -n "$WORK_DIR_REAL" ]]; then rm -rf -- "$WORK_DIR_REAL"; fi
rm -- "$STATE_FILE_REAL"
if [[ -n "${UDEMY5_STATE_DIR:-}" ]]; then rmdir -- "$STATE_DIR_REAL"; fi
echo 'LOCAL_TEMPORARY_FILES_REMOVED=true'
```

## 参考

- [Amazon Cognito M2M pricing](https://aws.amazon.com/cognito/pricing/)
- [Access token payload and M2M `sub`](https://docs.aws.amazon.com/cognito/latest/developerguide/amazon-cognito-user-pools-using-the-access-token.html)
- [User Pool issuer and OIDC Discovery](https://docs.aws.amazon.com/cognito/latest/developerguide/federation-endpoints.html)
- [Verifying Cognito JWTs](https://docs.aws.amazon.com/cognito/latest/developerguide/amazon-cognito-user-pools-using-tokens-verifying-a-jwt.html)
- [Cognito token endpoint parameters, including optional form client_id with Basic authentication](https://docs.aws.amazon.com/cognito/latest/developerguide/token-endpoint.html)
- [AWS CLI update instructions](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html)
- [CloudShell user-directory installation notes](https://docs.aws.amazon.com/cloudshell/latest/userguide/vm-specs.html)
- [PyJWT 2.15.1](https://pypi.org/project/PyJWT/2.15.1/)
