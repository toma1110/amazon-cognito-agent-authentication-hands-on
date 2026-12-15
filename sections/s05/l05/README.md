# S05 L05: PKCEでローカルFAQ APIを呼ぶ

この教材は、東京の専用Cognito Lite User Poolで架空の利用者を認証し、本人のPC上だけで動く読み取り専用FAQ APIにトークン種別とScopeを検査させます。FAQは固定の架空データです。AWSに作るのは専用User Pool、Resource Server、利用者用App Client、HTTPS prefix domain、架空のネイティブ利用者1人です。M2M、AgentCore、実在利用者・データは扱いません。

## 使うものと費用

- Windows/macOS/Linux PCでは、ChromeとPython 3.11以降を使います。
- AWS CLI v2は、既存のAWS IAM Identity Centerから指定された学習アカウントへログイン済みのCloudShell Bashで使います。認証情報を設定したCLIや`aws configure`、`aws sso login`は使いません。
- リージョンは東京 `ap-northeast-1` 固定。開始前にIdentity Centerで指定された学習用アカウントであることを本人が確認します。README、出力、記録にアカウント番号やARNを転記しません。
- 2026-12-08確認時点の東京Lite MAU料金は月10,000 MAU無料枠が適用される場合$0。1人の演習ユーザーは同じ月内の2回目サインインでMAUが増えず、無料枠を超える場合の増分見積もりは$0.0055/MAU。実請求額はここでは観測しません。Plus、SMS、メール送信、Multi-Regionは使いません。

## 1. CloudShellで専用環境を作る

### 状態保存先を確認する（AWS操作より先）

既定では状態fileをCloudShellのhomeへ保存します。homeが満杯の場合だけ、同じBash sessionでこの講義専用の一時directoryを作り、`UDEMY5_STATE_DIR`を全コマンドで使います。HOME自体は変更しません。

```bash
set -euo pipefail
set +x
REGION=ap-northeast-1
if [[ -n "${UDEMY5_STATE_DIR:-}" ]]; then STATE_DIR="$UDEMY5_STATE_DIR"; else STATE_DIR="$HOME"; fi
STATE_DIR_REAL="$(realpath -e -- "$STATE_DIR")"
CURRENT_UID="$(id -u)"
if [[ "$STATE_DIR_REAL" != "$STATE_DIR" || ! -d "$STATE_DIR_REAL" || -L "$STATE_DIR" || "$(stat -c %u -- "$STATE_DIR_REAL")" != "$CURRENT_UID" ]]; then echo '状態保存先の実体または所有者が一致しません。AWS操作を行わず停止します。'; exit 1; fi
if [[ -n "${UDEMY5_STATE_DIR:-}" ]]; then
  if [[ ! "$STATE_DIR_REAL" =~ ^/tmp/udemy5-state-s05-l05-[[:alnum:]]{6}$ || "$(stat -c %a -- "$STATE_DIR_REAL")" != 700 ]]; then echo '一時状態保存先の名前またはmodeが一致しません。停止します。'; exit 1; fi
elif [[ "$STATE_DIR_REAL" != "$(realpath -e -- "$HOME")" ]]; then echo '既定の状態保存先がCloudShell homeではありません。停止します。'; exit 1; fi
umask 077
WRITE_PROBE="$(mktemp "$STATE_DIR_REAL/.udemy5-write-probe-XXXXXX")" || { echo '書き込みprobeを作れません。AWS操作を行わず停止します。'; exit 1; }
if ! dd if=/dev/zero bs=16384 count=1 status=none | tr '\0' X > "$WRITE_PROBE" || ! python3 -c 'import pathlib,sys; b=pathlib.Path(sys.argv[1]).read_bytes(); assert len(b)==16384 and b==b"X"*16384' "$WRITE_PROBE"; then rm -f -- "$WRITE_PROBE"; echo '状態保存先へ16 KiBを書き込めません。probeだけを削除し停止します。'; exit 1; fi
PROBE_REAL="$(realpath -e -- "$WRITE_PROBE")"
if [[ "$(dirname -- "$PROBE_REAL")" != "$STATE_DIR_REAL" || "$(stat -c %u -- "$PROBE_REAL")" != "$CURRENT_UID" ]]; then rm -f -- "$WRITE_PROBE"; echo 'probeの場所か所有者が一致しません。停止します。'; exit 1; fi
rm -- "$PROBE_REAL"
[[ ! -e "$PROBE_REAL" ]] || { echo 'probeを削除できません。停止します。'; exit 1; }
```

最初のホームへの書き込み確認が成功した場合は、代替ディレクトリを作らず、同じBashでアカウント確認へ進みます。失敗すると、そのBashは停止します。その場合に限り、新しいBashで次のコマンドを実行して代替の保存先を作ります。`mktemp -d`は権限`700`の一意なディレクトリを作成します。

```bash
export UDEMY5_STATE_DIR="$(mktemp -d /tmp/udemy5-state-s05-l05-XXXXXX)"
stat -c '%a %u %n' -- "$UDEMY5_STATE_DIR"
```

新しいBashで保存先を設定したら、最初の「状態保存先を確認する」ブロックを上から同じBashでもう一度実行します。16 KiBの書き込みと読み戻しが成功した場合だけ、次のアカウント確認へ進みます。再度失敗した場合は停止します。表示された保存先のパスは、再開するときのために控えてください。これは秘密情報ではありません。パスは現在のCloudShell環境にだけ存在するため、後片付けと状態ファイルの削除が済むまでCloudShellを閉じないでください。再開時も同じパスを指定します。パスや状態ファイルを確認できない場合は、新しい一時ディレクトリやUser Poolを作らず停止します。

まずCloudShellでアカウントとCLI版を確認します。アカウントが指定された学習アカウントでなければ先へ進みません。数値やARNを記録へ貼りません。

```bash
aws --version
aws sts get-caller-identity --query '{Account:Account,Arn:Arn}' --output table
python3 -c 'import boto3'
```

新しいRunTagを一度だけ作り、以後同じCloudShell Bashで上から実行します。名前とRunTagは専用の識別子で、シークレットではありません。`set -x`は使いません。

```bash
set -euo pipefail
set +x
shopt -s nullglob
EXISTING_STATE=("$STATE_DIR_REAL"/udemy5-s05-l05-*.env)
HOME_EXISTING_STATE=("$HOME"/udemy5-s05-l05-*.env)
if ((${#EXISTING_STATE[@]})) || { [[ -n "${UDEMY5_STATE_DIR:-}" ]] && ((${#HOME_EXISTING_STATE[@]})); }; then echo '前回の状態fileがあります。overrideを解除し、保存先を読み取り照合してから続けます。'; exit 1; fi
REGION=ap-northeast-1
TAG="$(date -u +%Y%m%d%H%M%S)-${RANDOM}"
POOL_NAME="udemy5-s05-l05-${TAG}"
PREFIX="u5s05-${TAG}"
USER_NAME="learner-${TAG}"
RESOURCE_ID=faq
SEARCH_SCOPE=faq/search
CALLBACK=http://localhost:8765/callback
POOL_ID=''
CLIENT_ID=''
USER_CREATED=0
umask 077
STATE_FILE="$STATE_DIR_REAL/udemy5-s05-l05-${TAG}.env"
save_state() {
  local state_tmp
  state_tmp="$(mktemp "$STATE_DIR_REAL/.udemy5-s05-state-${TAG}.XXXXXX")" || return 1
  if ! cat >"$state_tmp" <<EOF
REGION='$REGION'
TAG='$TAG'
STATE_DIR='$STATE_DIR_REAL'
POOL_NAME='$POOL_NAME'
PREFIX='$PREFIX'
USER_NAME='$USER_NAME'
POOL_ID='$POOL_ID'
CLIENT_ID='$CLIENT_ID'
USER_CREATED='$USER_CREATED'
EOF
  then
    rm -f -- "$state_tmp"
    return 1
  fi
  if ! chmod 600 "$state_tmp" || ! mv -f -- "$state_tmp" "$STATE_FILE"; then
    rm -f -- "$state_tmp"
    return 1
  fi
}
```

認証ドメインの接頭辞を照会します。未使用を示す `None` が返ったときだけ、状態を保存してから専用のUser Poolを作ります。 続けて、検索の許可を定義するResource Serverを作ります。

- **「作成前に停止」と表示された場合**は、今回の状態ファイルはまだありません。接頭辞が使用中なら別の名前が必要です。照会や保存に失敗した場合は、原因を解消してください。新しいBashで保存先とアカウントを確認し、上のRunTagを作るブロックからやり直すと、新しい接頭辞が決まります。
- **すでに状態ファイルがある場合や、作成要求を送ったか分からない場合**は、やり直さず「中断後の再開」に進んでください。Pool IDが空でも、ファイルは削除しないでください。

```bash
if [[ -e "$STATE_FILE" || -L "$STATE_FILE" ]]; then
  echo '今回の状態ファイルがあります。作成を繰り返さず、片付けの手順で確認してください。'
  exit 1
fi
if ! OWNER="$(aws cognito-idp describe-user-pool-domain --region "$REGION" --domain "$PREFIX" --query 'DomainDescription.UserPoolId' --output text)" || [[ -z "$OWNER" ]]; then
  echo '作成前に停止しました。接頭辞の空きを確認できません。照会結果を確認してください。'
  exit 1
fi
if [[ "$OWNER" != 'None' ]]; then
  echo '作成前に停止しました。この接頭辞は使用中です。'
  exit 1
fi
if ! save_state; then
  echo '作成前に停止しました。状態を保存できません。保存先の容量と書き込み権限を確認してください。'
  exit 1
fi
POOL_ID="$(aws cognito-idp create-user-pool --region "$REGION" --pool-name "$POOL_NAME" --user-pool-tier LITE --deletion-protection INACTIVE --user-pool-tags "Purpose=udemy5-s05-l05,RunTag=$TAG" --query 'UserPool.Id' --output text)"
save_state
aws cognito-idp describe-user-pool --region "$REGION" --user-pool-id "$POOL_ID" --query 'UserPool.{Id:Id,Name:Name,Tier:UserPoolTier,DeletionProtection:DeletionProtection,RunTag:UserPoolTags.RunTag,PasswordPolicy:Policies.PasswordPolicy}' --output json
aws cognito-idp create-resource-server --region "$REGION" --user-pool-id "$POOL_ID" --identifier "$RESOURCE_ID" --name 'Synthetic FAQ API' --scopes ScopeName=search,ScopeDescription='Search synthetic FAQ'
```

この出力の `PasswordPolicy` は、後で演習用パスワードを決めるときに使います。

HTTPS Cognito prefix domainはmanaged login version 1（classic UI）で作ります。作成中は照会で待ち、createを繰り返しません。

```bash
aws cognito-idp create-user-pool-domain --region "$REGION" --user-pool-id "$POOL_ID" --domain "$PREFIX" --managed-login-version 1
aws cognito-idp describe-user-pool-domain --region "$REGION" --domain "$PREFIX" --query 'DomainDescription.{Status:Status,UserPoolId:UserPoolId,ManagedLoginVersion:ManagedLoginVersion}' --output table
```

`Status=ACTIVE`かつPool ID一致を確認してから、公開クライアントを作ります。Client Secretは生成しません。許可Scopeには`openid`と`faq/search`を設定し、実習で`openid`だけを要求する認可も可能にします。ログイン画面は標準のclassic UIを使います。

```bash
CLIENT_ID="$(aws cognito-idp create-user-pool-client --region "$REGION" --user-pool-id "$POOL_ID" --client-name faq-web --no-generate-secret --supported-identity-providers COGNITO --callback-urls "$CALLBACK" --allowed-o-auth-flows code --allowed-o-auth-scopes openid "$SEARCH_SCOPE" --allowed-o-auth-flows-user-pool-client --query 'UserPoolClient.ClientId' --output text)"
save_state
aws cognito-idp set-ui-customization --region "$REGION" --user-pool-id "$POOL_ID" --client-id "$CLIENT_ID" --css '.banner-customizable { background-color: #f0f0f0; }' --query 'UICustomization.CSSVersion' --output text
printf '今回のClient ID: %s\n架空ユーザー名: %s\n' "$CLIENT_ID" "$USER_NAME"
aws cognito-idp describe-user-pool-client --region "$REGION" --user-pool-id "$POOL_ID" --client-id "$CLIENT_ID" --query 'UserPoolClient.{Name:ClientName,ClientId:ClientId,HasSecret:ClientSecret!=`null`,OAuthEnabled:AllowedOAuthFlowsUserPoolClient,Flows:AllowedOAuthFlows,Scopes:AllowedOAuthScopes,Callbacks:CallbackURLs,Providers:SupportedIdentityProviders}' --output json
```

第4章と同じ名前の `faq-web` ですが、ここで使うのは今作ったアプリクライアントです。最後のJSONを次の表と照合します。配列の順番は問いません。

| 項目 | 今回の設定 |
| --- | --- |
| `Name` と `ClientId` | `faq-web` と、直前の「今回のClient ID」と同じ値 |
| `HasSecret` と `OAuthEnabled` | それぞれ `false` と `true` |
| `Providers` と `Flows` | それぞれ `COGNITO` のみ、`code` のみ |
| `Scopes` | `openid` と `faq/search` の2つ |
| `Callbacks` | `http://localhost:8765/callback` のみ |

値が違う場合や照会できなかった場合は、ユーザーを作らずに停止します。作成コマンドは再実行せず、状態ファイルを残して[中断後の再開](#中断後の再開)に進んでください。

### 演習用パスワードの準備

1. 「架空ユーザー名」に表示された `learner-` で始まる名前を控えます。後で手元のPCのChromeからサインインするときに使います。
2. User Pool作成直後の `PasswordPolicy` を見て、この演習専用のパスワードを新しく決めます。`MinimumLength` 以上の文字数にし、`RequireUppercase`（英大文字）、`RequireLowercase`（英小文字）、`RequireNumbers`（数字）、`RequireSymbols`（記号）のうち、`true` の種類をそれぞれ1文字以上含めます。ほかで使っているパスワードは使いません。
3. 次のブロックを **先頭の `{` から最後の `}` まで** CloudShellに貼り付けて実行します。「一時パスワード」と表示されてから、決めた値だけを入力し、Enterを押します。入力した文字は表示されません。

架空ユーザーを1人作り、入力した一時パスワードをそのままサインイン用に確定します。パスワードは標準入力で渡し、コマンド引数・画面・ファイル・履歴には残しません。`SUPPRESS` により招待は送信しません。

```bash
{
  unset TEMP_PASSWORD
  if ! IFS= read -rsp 'この架空ユーザー用の強い一時パスワードを入力（非表示）: ' TEMP_PASSWORD || [[ -z "$TEMP_PASSWORD" ]]; then
    unset TEMP_PASSWORD
    printf '\n入力がないためユーザーを作成せずに停止します。\n'
    exit 1
  fi
  printf '\n'
  printf '%s' "$TEMP_PASSWORD" | python3 -c 'import boto3,sys; r,p,u=sys.argv[1:]; boto3.client("cognito-idp",region_name=r).admin_create_user(UserPoolId=p,Username=u,TemporaryPassword=sys.stdin.read(),MessageAction="SUPPRESS",UserAttributes=[{"Name":"preferred_username","Value":"FAQ-Learner"}])' "$REGION" "$POOL_ID" "$USER_NAME"
  USER_CREATED=1
  save_state
  printf '%s' "$TEMP_PASSWORD" | python3 -c 'import boto3,sys; r,p,u=sys.argv[1:]; boto3.client("cognito-idp",region_name=r).admin_set_user_password(UserPoolId=p,Username=u,Password=sys.stdin.read(),Permanent=True)' "$REGION" "$POOL_ID" "$USER_NAME"
  unset TEMP_PASSWORD
  echo '設定が完了しました。初回から同じパスワードでサインインできます。'
}
```

「設定が完了しました」と表示されたら、次の手順に進みます。途中で止まった場合は、状態ファイルを残して[中断後の再開](#中断後の再開)に進んでください。`USER_CREATED=1` だけでは、パスワードの確定まで成功したかは分かりません。

## 2. ローカルアプリを準備する

[採用済み固定版の教材ZIP（commit 391262ce）](https://codeload.github.com/toma1110/amazon-cognito-agent-authentication-hands-on/zip/391262ce37c85c58c6c8039961a75939c4b63547)を手元のPCにダウンロードします。

ZIPを展開し、展開された教材の中で`sections/s05/l05`を開きます。`app.py`と`requirements.txt`があるフォルダーで、以降のローカル端末のコマンドを実行します。

専用の仮想環境に固定版の検証ライブラリを入れます。端末を他人へ共有せず、HTTPアクセスログやshell traceを有効にしません。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

macOS/Linuxでは次のようにします。

```bash
python3 -m venv .venv
./.venv/bin/python -m pip install -r requirements.txt
```

CloudShellでUser Poolのissuer設定とprefix domainを確認します。Issuerは`IssuerConfiguration.Type`だけから構成します。Typeが`ORIGINAL`または未返却（`None`）なら`https://cognito-idp.$REGION.amazonaws.com/$POOL_ID`、`UPDATED`なら`https://issuer-cognito-idp.$REGION.amazonaws.com/$POOL_ID`を使い、それ以外のTypeは停止します。domain hostnameは`$PREFIX.auth.$REGION.amazoncognito.com`から組み立て、DescribeDomainのowner・`ACTIVE`・Managed Login version 1を確認します。最後にDiscovery metadataが期待するissuer、authorize/token endpoint、JWKS URIと完全一致する場合だけアプリを起動します。値を記録へ転記する際、アカウント番号やトークンは扱いません。

```bash
POOL_META="$(aws cognito-idp describe-user-pool --region "$REGION" --user-pool-id "$POOL_ID" --query 'UserPool.{Id:Id,IssuerType:IssuerConfiguration.Type}' --output json)"
ISSUER="$(python3 - "$POOL_META" "$REGION" "$POOL_ID" <<'PY'
import json,sys
p=json.loads(sys.argv[1])
region,pool_id=sys.argv[2:]
if p.get('Id') != pool_id: raise SystemExit('Pool IDが一致しません。停止してください。')
kind=p.get('IssuerType') or 'ORIGINAL'
if kind == 'ORIGINAL':
    issuer=f'https://cognito-idp.{region}.amazonaws.com/{pool_id}'
elif kind == 'UPDATED':
    issuer=f'https://issuer-cognito-idp.{region}.amazonaws.com/{pool_id}'
else:
    raise SystemExit('Issuer Typeが未対応です。停止してください。')
print(issuer)
PY
)"
unset POOL_META
DOMAIN_JSON="$(aws cognito-idp describe-user-pool-domain --region "$REGION" --domain "$PREFIX" --output json)"
DOMAIN="$(python3 - "$DOMAIN_JSON" "$REGION" "$PREFIX" "$POOL_ID" <<'PY'
import json,sys
d=json.loads(sys.argv[1]).get('DomainDescription',{})
region,prefix,pool_id=sys.argv[2:]
if d.get('UserPoolId') != pool_id or d.get('Status') != 'ACTIVE' or d.get('ManagedLoginVersion') != 1:
    raise SystemExit('Domain owner、ACTIVE状態、Managed Login version 1を確認できません。停止してください。')
print(f'{prefix}.auth.{region}.amazoncognito.com')
PY
)"
unset DOMAIN_JSON
[[ "$REGION" == ap-northeast-1 && "$ISSUER" == https://* && "$DOMAIN" == "$PREFIX.auth.$REGION.amazoncognito.com" ]] || { echo '期待する東京のissuer/domainと一致しません。停止してください。'; exit 1; }
python3 - "$ISSUER/.well-known/openid-configuration" "$ISSUER" "https://$DOMAIN" <<'PY'
import json,sys,urllib.request
with urllib.request.urlopen(sys.argv[1], timeout=15) as r: d=json.load(r)
expected={'issuer':sys.argv[2], 'authorization_endpoint':sys.argv[3]+'/oauth2/authorize', 'token_endpoint':sys.argv[3]+'/oauth2/token', 'jwks_uri':sys.argv[2]+'/.well-known/jwks.json'}
if any(d.get(k) != v for k,v in expected.items()): raise SystemExit('Discovery metadataが期待値と一致しません。停止してください。')
print('Discovery issuer、HTTPS authorization/token endpoint、JWKS URIを完全一致で確認しました。')
PY
if [[ -z "$CLIENT_ID" || "$USER_CREATED" != 1 ]]; then echo 'Client IDまたは架空利用者の作成を確認できません。状態ファイルを残して停止してください。'; exit 1; fi
printf 'PCで使うissuer: %s\nPCで使うdomain hostname: %s\nPCで使う公開App Client ID: %s\nChromeで使う架空ユーザー名: %s\n' "$ISSUER" "$DOMAIN" "$CLIENT_ID" "$USER_NAME"
```

Discovery確認が成功し、状態ファイルに記録されたClient IDが空でなく、架空利用者の作成済みフラグが立っている場合だけ、表示される値を次の引数に対応させてPCの起動例へ入力します。

- `--issuer`には、CloudShellに表示された発行元URLを指定します。`https://`から始まる完全なURLで、末尾に`/`は付けません。
- `--domain`には、CloudShellに表示されたドメインのホスト名だけを指定します。`https://`や後続のパスは含めません。
- `--client-id`には、CloudShellに表示された公開Client IDを指定します。

Chromeでログインするときに使う架空ユーザー名も、同じ出力に表示します。この名前はPCの起動コマンドには入力しません。起動例の二重引用符は残し、山括弧`<...>`で囲まれた説明を、対応するCloudShellの値に置き換えます。アプリは`127.0.0.1`だけで接続を受け付けます。戻り先は`http://localhost:8765/callback`です。ポート転送やLANへの公開はしません。

```powershell
.\.venv\Scripts\python.exe app.py --issuer "<CloudShellで確認したissuer>" --domain "<CloudShellで確認したdomain hostname>" --client-id "<CloudShellで確認した公開App Client ID>"
```

macOS/Linuxでは次を実行します。

```bash
./.venv/bin/python app.py --issuer "<CloudShellで確認したissuer>" --domain "<CloudShellで確認したdomain hostname>" --client-id "<CloudShellで確認した公開App Client ID>"
```

ローカルアプリを起動したPC（Windows/macOS/Linux）でChromeを開き、`http://localhost:8765/`へアクセスします。**FAQ検索Scopeでサインイン**を選び、CognitoのHTTPSログイン画面で架空ユーザー名と演習用パスワードを入力します。callback後、**VPN**などの検索対象を選び、**アクセストークンでFAQ検索**を押します。期待結果はHTTP 200と、選んだ話題の架空FAQ 1件です。

続けて**IDトークンでFAQ検索**を押します。期待結果はHTTP 401 `access_token_required`です。APIは署名を確認した後、Scopeより先にトークン種別を検査します。

Scope不足を確認するには、アプリのトップへ戻り**openidのみでサインイン**を一度選びます。同じ架空ユーザーを使い、新規ユーザーは作りません。要求Scopeは`openid`だけです。Cognitoがブラウザーの既存ログインを再利用することがあります。callback後に**ScopeなしアクセストークンでFAQ検索**を押すと、期待結果はHTTP 403 `required_scope_missing`です。APIは発行済みtoken claimを読み、tokenを変更しません。各flowは認可コード、ランダムなS256 PKCE verifier、`state`、`nonce`を使います。code交換はHTTPS token endpointへ直接送ります。短時間だけ有効なHttpOnly SameSite=Lax cookieをcallback stateに結び付け、stateは一度だけ消費します。

**403を試す前に409が出たとき**　`sign_in_with_openid_only_first` は、検索用の権限がある状態で「Scopeなし」のボタンを押したときにアプリが返す案内です。トップで「openidのみでサインイン」を選び、戻ってから「ScopeなしアクセストークンでFAQ検索」をもう一度押してください。利用者を作り直す必要はありません。

初回は東京のCloudShell内でHTTPクライアントを使い、その後、WindowsのPCでChromeからサインインして確認しました。どちらも検索は200、IDトークンでの検索は401、検索に必要なスコープを持たないアクセストークンでの検索は403でした。

画面とPython HTTP handlerは認可コード、token、password、request query stringを出力しません。tokenはサーバーのメモリに保持し、ブラウザーへ返しません。HttpOnly SameSite session cookieで利用するtokenを選びます。ローカルUI adapterは選んだtokenを別の検証routeへサーバー間の`Authorization: Bearer` requestとして渡します。ブラウザーはtokenを送受信しません。検証routeは信頼するissuerのJWKSで署名・有効期限・issuerを確認し、その後`token_use=access`、`client_id`、`faq/search`の順に照合します。このUser Pool access tokenのflowでは`aud`を必須にしません。FAQは固定された架空データで、指定話題だけを返す読み取り専用APIです。サーバーはloopbackにbindします。

token交換に失敗した場合、アプリには一般化したエラーだけが表示されます。再試行の前に公開Client設定、callback URL、issuer、Discovery metadataを照合します。認可コード、credential、token responseをログやチャットへ貼りません。Scope拒否例には分離した`openid` sign-inを使い、tokenを編集しません。

## 3. 停止と後片付け

PCで起動したPythonサーバーは、起動した端末でCtrl+Cを押して止めます。以下は実習に使った東京リージョンのCloudShellで行います。Bashを開き直した場合は、先に[中断後の再開](#中断後の再開)で状態を読み戻してください。

### 片付けの開始位置を決める

次のブロックで、実習時のアカウントとロール、今回のPool ID・名前・実行タグを確認します。違う場合や、今回の対象だと判断できない場合は、状態ファイルを残して停止してください。アカウント番号とARNは記録しません。

```bash
set -euo pipefail
set +x
unset CLEANUP_STEP VERIFIED_GONE CHECKED_USER
aws sts get-caller-identity --query '{Account:Account,Arn:Arn}' --output table
[[ "$REGION" == ap-northeast-1 && "$POOL_NAME" == "udemy5-s05-l05-$TAG" && "$PREFIX" == "u5s05-$TAG" && "$USER_NAME" == "learner-$TAG" && "$POOL_ID" =~ ^ap-northeast-1_[A-Za-z0-9]+$ ]] || { echo 'RunTagまたは対象形式が違います。停止してください。'; exit 1; }
[[ -n "$CLIENT_ID" && "$USER_CREATED" == 1 ]] || { echo '作成状況が不明です。状態ファイルを残して停止します。'; exit 1; }
printf 'Pool ID=%s  Pool名=%s  RunTag=%s\n' "$POOL_ID" "$POOL_NAME" "$TAG"
```

**最後に送った削除要求**を次の表で選びます。応答を待つ間に中断した場合も、送った要求を選びます。送ったかどうか分からない場合は推測せず、状態ファイルを残して学習環境の管理者に相談してください。

| 状況 | 入力する英単語 | 入力後の進み先 |
| --- | --- | --- |
| 初めて片付ける。まだ削除を送っていない | `none` | 削除前の照合 |
| ドメインの削除まで送った | `domain` | 削除前の照合。ドメインは照会だけ |
| 演習用ユーザーの削除まで送った | `user` | 削除前の照合。ドメインとユーザーは照会だけ |
| Poolの削除まで送った | `pool` | [削除後の残存確認](#削除後の残存確認)だけ |

表示されたPool IDが実習時のIDと一致した場合だけ、次のブロックをまとめて貼り付け、入力を促されたら表の英単語を一つ入力してください。

```bash
{
  read -r -p '最後に削除を送った対象（none / domain / user / pool）: ' CLEANUP_STEP
  case "$CLEANUP_STEP" in
    none|domain|user) echo '削除前の照合へ進んでください。' ;;
    pool) echo '削除手順は飛ばし、削除後の残存確認へ進んでください。' ;;
    *) echo '状態ファイルを残して停止します。'; exit 1 ;;
  esac
}
```

### 削除前の照合

`none`・`domain`・`user` の場合だけ実行します。Pool ID・名前・実行タグ・削除保護と、App Client、演習用ユーザーを確認します。ユーザーの削除を送った場合だけ、対象の利用者が見つからないことを確認します。権限や通信のエラーが出た場合は、状態ファイルを残して停止します。

```bash
unset CHECKED_USER
case "$CLEANUP_STEP" in none|domain|user) ;; *) echo '削除操作をせず停止します。'; exit 1 ;; esac
check_pool() {
POOL_JSON="$(aws cognito-idp describe-user-pool --region "$REGION" --user-pool-id "$POOL_ID" --query 'UserPool.{Id:Id,Name:Name,RunTag:UserPoolTags.RunTag,Protection:DeletionProtection}' --output json)"
python3 - "$POOL_JSON" "$POOL_ID" "$POOL_NAME" "$TAG" <<'PY'
import json,sys
p=json.loads(sys.argv[1])
if (p.get('Id'),p.get('Name'),p.get('RunTag'),p.get('Protection'))!=(*sys.argv[2:],'INACTIVE'):
    raise SystemExit('Poolの対象または削除保護が一致しません。停止します。')
print('削除対象PoolのID・名前・RunTag・DeletionProtectionを照合しました。')
PY
unset POOL_JSON
}
check_pool
aws cognito-idp describe-user-pool-client --region "$REGION" --user-pool-id "$POOL_ID" --client-id "$CLIENT_ID" --query 'UserPoolClient.{ClientId:ClientId,Name:ClientName,HasSecret:ClientSecret!=`null`,Callbacks:CallbackURLs,Scopes:AllowedOAuthScopes,Flows:AllowedOAuthFlows}' --output table
if USER_INFO="$(aws cognito-idp admin-get-user --region "$REGION" --user-pool-id "$POOL_ID" --username "$USER_NAME" --query '{Username:Username,Enabled:Enabled}' --output table 2>&1)"; then
  [[ "$CLEANUP_STEP" != user ]] || { echo '利用者が残っています。削除を再送せず停止します。'; exit 1; }
  printf '%s\n' "$USER_INFO"
elif [[ "$CLEANUP_STEP" != user || "$USER_INFO" != *"(UserNotFoundException)"* ]]; then
  echo '利用者の状態を確認できません。状態ファイルを残して停止します。'
  exit 1
else
  echo '対象の演習用ユーザーが見つからないことを確認しました。'
fi
unset USER_INFO
aws cognito-idp describe-user-pool-domain --region "$REGION" --domain "$PREFIX" --query 'DomainDescription.{UserPoolId:UserPoolId,Status:Status}' --output table
CHECKED_USER="$POOL_ID:$USER_NAME:$CLEANUP_STEP"
```

表示されたClient IDと、ユーザーが残っている場合はそのユーザー名も、今回のものと照合します。ドメインの所有者が別のPoolなら停止します。照合できたら次に進んでください。

### ドメインを外す

次のブロックをまとめて実行します。`none` で、ドメインが今回のPoolに属し `ACTIVE` の場合だけ削除を送ります。`domain` または `user` で再開した場合も、このブロックを実行してください。削除要求は送らず、現在の状態を表示します。削除中に要求を送り直しません。

```bash
check_domain() {
  local domain_json
  domain_json="$(aws cognito-idp describe-user-pool-domain --region "$REGION" --domain "$PREFIX" --output json)"
  python3 - "$domain_json" "$POOL_ID" "$1" <<'PY'
import json,sys
d=json.loads(sys.argv[1]).get('DomainDescription')
if not isinstance(d,dict): raise SystemExit('ドメインの状態を確認できません。停止します。')
if sys.argv[3]=="active":
    if d.get("UserPoolId")!=sys.argv[2] or d.get("Status")!="ACTIVE":
        raise SystemExit("今回のPoolの有効なドメインと確認できません。削除せず停止します。")
elif d!={}:
    raise SystemExit("ドメインの消失を確認できません。削除を再送せず、状態ファイルを残して停止します。")
PY
}
[[ "${CHECKED_USER:-}" == "$POOL_ID:$USER_NAME:$CLEANUP_STEP" ]] || { echo '削除前の照合が必要です。'; exit 1; }
case "$CLEANUP_STEP" in
  none)
    check_pool
    check_domain active
    CLEANUP_STEP=domain
    aws cognito-idp delete-user-pool-domain --region "$REGION" --user-pool-id "$POOL_ID" --domain "$PREFIX"
    CHECKED_USER="$POOL_ID:$USER_NAME:domain"
    ;;
  domain|user) ;;
  *) exit 1 ;;
esac
aws cognito-idp describe-user-pool-domain --region "$REGION" --domain "$PREFIX" --output json
```

`DELETING` の間は、次の照会だけを繰り返します。`DomainDescription` が空のオブジェクト（`{}`）になったら次へ進みます。削除を送った後も `ACTIVE` と表示される場合、別の所有者が表示された場合、状態が分からない場合は、再送せずに状態ファイルを残し、学習環境の管理者に相談します。

```bash
aws cognito-idp describe-user-pool-domain --region "$REGION" --domain "$PREFIX" --output json
```

### 演習用ユーザーとPoolを片付ける

直前にPoolとドメインを再照合します。`user` で再開した場合は、上で利用者の不在を確認済みなのでPoolだけを削除します。専用Poolを削除すると、その中のApp ClientとResource Serverも削除されます。

```bash
[[ "${CHECKED_USER:-}" == "$POOL_ID:$USER_NAME:$CLEANUP_STEP" ]] || { echo '削除前の照合が必要です。'; exit 1; }
case "$CLEANUP_STEP" in domain|user) ;; *) exit 1 ;; esac
check_pool
check_domain absent
if [[ "$CLEANUP_STEP" == domain ]]; then
  CLEANUP_STEP=user
  aws cognito-idp admin-delete-user --region "$REGION" --user-pool-id "$POOL_ID" --username "$USER_NAME"
fi
CLEANUP_STEP=pool
aws cognito-idp delete-user-pool --region "$REGION" --user-pool-id "$POOL_ID"
```

### 削除後の残存確認

Poolの削除を送った後はここから確認します。Poolが残っている、ドメインが空でない、または照会に失敗した場合は、削除を再送せず、状態ファイルを残して学習環境の管理者に相談します。Poolの照会で `ResourceNotFoundException` が返った場合だけ、対象のPoolが見つからなかったと判断します。

```bash
[[ "${CLEANUP_STEP:-}" == pool && "$REGION" == ap-northeast-1 && "$POOL_ID" =~ ^ap-northeast-1_[A-Za-z0-9]+$ && "$PREFIX" == "u5s05-$TAG" ]] || { echo '対象と開始位置を確認してください。'; exit 1; }
unset VERIFIED_GONE
set +e
POOL_AFTER="$(aws cognito-idp describe-user-pool --region "$REGION" --user-pool-id "$POOL_ID" --output json 2>&1)"
POOL_STATUS=$?
set -e
if [[ "$POOL_STATUS" -eq 0 ]]; then echo 'Poolが残っています。状態ファイルを残します。'; exit 1
elif [[ "$POOL_AFTER" == *"(ResourceNotFoundException)"* ]]; then echo '対象PoolのResourceNotFoundExceptionを確認しました。'
else echo 'Pool削除は未確認です。状態ファイルを残してください。'; exit 1; fi
unset POOL_AFTER
DOMAIN_JSON="$(aws cognito-idp describe-user-pool-domain --region "$REGION" --domain "$PREFIX" --output json)"
python3 - "$DOMAIN_JSON" <<'PY'
import json,sys
if json.loads(sys.argv[1]).get("DomainDescription")!={}:
    raise SystemExit("ドメインの消失は未確認です。状態ファイルを残してください。")
PY
unset DOMAIN_JSON
VERIFIED_GONE="$POOL_ID"
echo '今回のPoolとドメインの残存なしを確認しました。'
```

「今回のPoolとドメインの残存なしを確認しました」と表示された場合だけ、次のブロックで状態ファイルを削除します。リージョン、リソース名とID、3つのHTTP結果、料金の見積区分、片付けの結果と残課題だけを記録します。パスワード、認可コード、トークン、アカウント番号、ARNは記録しません。削除後は自分で開いたCloudShellセッションを閉じます。

```bash
[[ -n "${VERIFIED_GONE:-}" && "$VERIFIED_GONE" == "$POOL_ID" && "$STATE_FILE" == "$STATE_DIR_REAL/udemy5-s05-l05-$TAG.env" ]] || { echo '残存確認が必要です。状態ファイルを残して停止します。'; exit 1; }
if grep -Eq 'PASSWORD|SECRET|TOKEN|CODE' "$STATE_FILE"; then echo '状態ファイルに想定外の秘匿項目があります。値を表示せずに調べてください。'; exit 1; fi
STATE_FILE_REAL="$(realpath -e -- "$STATE_FILE")"
if [[ -n "${UDEMY5_STATE_DIR:-}" ]]; then
  if [[ "$STATE_DIR_REAL" != /tmp/udemy5-state-s05-l05-* || "$(stat -c %u -- "$STATE_DIR_REAL")" != "$(id -u)" || "$(stat -c %a -- "$STATE_DIR_REAL")" != 700 ]]; then echo '一時状態保存先を確認できません。残したまま停止します。'; exit 1; fi
  python3 - "$STATE_DIR_REAL" "$STATE_FILE_REAL" <<'PY'
import os,sys
if os.listdir(sys.argv[1])!=[os.path.basename(sys.argv[2])]:
    raise SystemExit('一時保存先に別のファイルがあります。何も消さず、学習環境の管理者に相談してください。')
PY
fi
if [[ "$(dirname -- "$STATE_FILE_REAL")" != "$STATE_DIR_REAL" || -L "$STATE_FILE" || "$(stat -c %u -- "$STATE_FILE_REAL")" != "$(id -u)" || "$(stat -c %a -- "$STATE_FILE_REAL")" != 600 ]]; then echo '状態ファイルのpath、owner、modeが一致しません。削除せず停止します。'; exit 1; fi
rm -- "$STATE_FILE_REAL"
if [[ -n "${UDEMY5_STATE_DIR:-}" ]]; then rmdir -- "$STATE_DIR_REAL"; fi
```

### 中断後の再開

CloudShellのセッションが切れた場合、新しいAWSリソースを作る前に状態ファイルを照合します。新しいBashでは、まず次の2行でエラー停止設定を戻します。

```bash
set -euo pipefail
set +x
```

一時状態保存先を使っていた場合だけ、控えたパスを環境変数に設定します。次をまとめて貼り付け、入力を促されたら、`/tmp/udemy5-state-s05-l05-`から始まる表示済みのパス全体を入力します。

```bash
{
  read -r -p '前回控えた一時保存先パスを入力してください: ' UDEMY5_STATE_DIR
  [[ -n "$UDEMY5_STATE_DIR" ]] || { echo '一時保存先パスがありません。停止してください。'; exit 1; }
  export UDEMY5_STATE_DIR
}
```

CloudShellのホームディレクトリに保存した場合は、`UDEMY5_STATE_DIR`を設定しません。続く確認は読み取り専用で、再開時に書き込み確認はしません。一時ディレクトリが見つからない場合は作り直さず停止します。既存ファイルが1つだけの場合、所有者、通常ファイルであること、権限が`600`であること、シンボリックリンクでないこと、ファイル名、記録されたキー、東京リージョン、RunTag、User Pool名、prefix、ユーザー名、IDの形式を確認します。検証した値だけをBash変数へ戻し、ファイルをシェルコマンドとして読み込みません。状態ファイルに秘密情報や演習用パスワードは保存しません。ファイルが複数ある場合や、値またはAWSへの照会結果が一致しない場合は停止します。

```bash
if [[ -n "${UDEMY5_STATE_DIR:-}" ]]; then STATE_DIR="$UDEMY5_STATE_DIR"; else STATE_DIR="$HOME"; fi
STATE_DIR_REAL="$(realpath -e -- "$STATE_DIR")"
if [[ "$STATE_DIR_REAL" != "$STATE_DIR" || -L "$STATE_DIR" || "$(stat -c %u -- "$STATE_DIR_REAL")" != "$(id -u)" ]]; then echo '状態保存先を確認できません。停止します。'; exit 1; fi
if [[ -n "${UDEMY5_STATE_DIR:-}" ]]; then [[ "$STATE_DIR_REAL" =~ ^/tmp/udemy5-state-s05-l05-[[:alnum:]]{6}$ && "$(stat -c %a -- "$STATE_DIR_REAL")" == 700 ]] || { echo '一時状態保存先を確認できません。停止します。'; exit 1; }; else [[ "$STATE_DIR_REAL" == "$(realpath -e -- "$HOME")" ]] || { echo 'home pathが一致しません。停止します。'; exit 1; }; fi
shopt -s nullglob
EXISTING_STATE=("$STATE_DIR_REAL"/udemy5-s05-l05-*.env)
if ((${#EXISTING_STATE[@]} != 1)); then echo '状態ファイルが1つではありません。停止してください。'; exit 1; fi
STATE_FILE="${EXISTING_STATE[0]}"
STATE_VALUES="$(python3 - "$STATE_FILE" "$STATE_DIR_REAL" <<'PY'
import os,re,stat,sys
p=sys.argv[1]; state_dir=os.path.realpath(sys.argv[2]); st=os.lstat(p)
if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or stat.S_IMODE(st.st_mode)!=0o600 or st.st_uid!=os.geteuid(): raise SystemExit('安全でない状態ファイルです。')
expected_old={'REGION','TAG','POOL_NAME','PREFIX','USER_NAME','POOL_ID','CLIENT_ID','USER_CREATED'}
expected_new=expected_old|{'STATE_DIR'}
rows={}
for line in open(p,encoding='ascii'):
 m=re.fullmatch(r"([A-Z_]+)='([A-Za-z0-9._/-]*)'\n?",line)
 if not m or m.group(1) in rows or (m.group(1)!='STATE_DIR' and '/' in m.group(2)): raise SystemExit('状態ファイル形式が不正です。')
 rows[m.group(1)]=m.group(2)
if set(rows) not in (expected_old,expected_new): raise SystemExit('状態ファイルのkey集合が一致しません。')
t=rows['TAG']; pool=re.fullmatch(r'ap-northeast-1_[A-Za-z0-9]+',rows['POOL_ID'])
if (rows['REGION']!='ap-northeast-1' or not re.fullmatch(r'\d{14}-\d{1,5}',t)
 or rows['POOL_NAME']!='udemy5-s05-l05-'+t or rows['PREFIX']!='u5s05-'+t
 or rows['USER_NAME']!='learner-'+t or rows['USER_CREATED'] not in {'0','1'}
 or (rows['POOL_ID'] and not pool) or (rows['CLIENT_ID'] and (not rows['POOL_ID'] or not re.fullmatch(r'[A-Za-z0-9]+',rows['CLIENT_ID'])))):
 raise SystemExit('状態ファイルの値がS05対象と一致しません。')
if os.path.realpath(os.path.dirname(p))!=state_dir or rows.get('STATE_DIR',state_dir)!=state_dir or os.path.basename(p)!='udemy5-s05-l05-'+t+'.env': raise SystemExit('状態ファイル名または保存先が一致しません。')
if set(rows)==expected_old and state_dir!=os.path.realpath(os.path.expanduser('~')): raise SystemExit('旧形式のstateはCloudShell homeだけで復旧できます。')
rows.setdefault('STATE_DIR',state_dir)
for k in ('REGION','TAG','STATE_DIR','POOL_NAME','PREFIX','USER_NAME','POOL_ID','CLIENT_ID','USER_CREATED'): print(k+'='+rows[k])
PY
)"
while IFS='=' read -r key value; do case "$key" in REGION) REGION="$value";; TAG) TAG="$value";; STATE_DIR) [[ "$value" == "$STATE_DIR_REAL" ]] || { echo 'State directory mismatch.'; exit 1; };; POOL_NAME) POOL_NAME="$value";; PREFIX) PREFIX="$value";; USER_NAME) USER_NAME="$value";; POOL_ID) POOL_ID="$value";; CLIENT_ID) CLIENT_ID="$value";; USER_CREATED) USER_CREATED="$value";; *) echo 'Unexpected state key; stop.'; exit 1;; esac; done <<<"$STATE_VALUES"
unset STATE_VALUES
save_state() { STATE_TMP="$(mktemp "$STATE_DIR_REAL/.udemy5-s05-state-${TAG}.XXXXXX")" || return 1; if ! printf "REGION='%s'\nTAG='%s'\nSTATE_DIR='%s'\nPOOL_NAME='%s'\nPREFIX='%s'\nUSER_NAME='%s'\nPOOL_ID='%s'\nCLIENT_ID='%s'\nUSER_CREATED='%s'\n" "$REGION" "$TAG" "$STATE_DIR_REAL" "$POOL_NAME" "$PREFIX" "$USER_NAME" "$POOL_ID" "$CLIENT_ID" "$USER_CREATED" >"$STATE_TMP"; then rm -f -- "$STATE_TMP"; return 1; fi; chmod 600 "$STATE_TMP"; if ! mv -f -- "$STATE_TMP" "$STATE_FILE"; then rm -f -- "$STATE_TMP"; return 1; fi; }
aws sts get-caller-identity --query '{Account:Account,Arn:Arn}' --output table
printf '保存したPool ID=%s  Pool名=%s  RunTag=%s\n' "${POOL_ID:-未保存}" "$POOL_NAME" "$TAG"
```

実習時のアカウントとロール、今回の実行タグを照合します。一致しない場合や操作した範囲が分からない場合は、状態ファイルを残して停止してください。

- **すでに削除を始めた場合**は、ここで復元を終えます。保存したPool IDが実習時のIDと一致する場合だけ、[片付けの開始位置を決める](#片付けの開始位置を決める)へ進みます。IDが未保存の場合は削除や再作成をせず、学習環境の管理者に相談します。
- **まだ削除を始めていない場合**は、下のブロックで既存のPoolとドメインを照合します。Pool IDが「未保存」のときは、名前が一致する候補が1件の場合だけそのIDを入力します。実行タグは続く照会で確認します。候補が複数の場合はCtrl+Cで停止してください。

```bash
if [[ -z "$POOL_ID" ]]; then
  aws cognito-idp list-user-pools --region "$REGION" --max-results 60 --query "UserPools[?Name=='$POOL_NAME'].[Id,Name]" --output table
  read -r -p '候補が1件の場合はそのPool IDを入力。候補なしなら空欄: ' CANDIDATE_POOL_ID
  if [[ -z "$CANDIDATE_POOL_ID" ]]; then echo 'Pool作成の有無を未確認です。新規作成・削除せず、ListUserPoolsを再確認してください。'; exit 1; fi
  if [[ ! "$CANDIDATE_POOL_ID" =~ ^ap-northeast-1_[A-Za-z0-9]+$ ]]; then echo 'Pool ID形式が違います。停止してください。'; exit 1; fi
  POOL_JSON="$(aws cognito-idp describe-user-pool --region "$REGION" --user-pool-id "$CANDIDATE_POOL_ID" --query 'UserPool.{Id:Id,Name:Name,RunTag:UserPoolTags.RunTag}' --output json)"
  python3 - "$POOL_JSON" "$CANDIDATE_POOL_ID" "$POOL_NAME" "$TAG" <<'PY'
import json,sys
p=json.loads(sys.argv[1])
if p.get('Id')!=sys.argv[2] or p.get('Name')!=sys.argv[3] or p.get('RunTag')!=sys.argv[4]: raise SystemExit('Pool ID・名前・RunTagが一致しません。停止してください。')
PY
  unset POOL_JSON
  POOL_ID="$CANDIDATE_POOL_ID"; unset CANDIDATE_POOL_ID; save_state
fi
POOL_JSON="$(aws cognito-idp describe-user-pool --region "$REGION" --user-pool-id "$POOL_ID" --query 'UserPool.{Id:Id,Name:Name,RunTag:UserPoolTags.RunTag}' --output json)"
python3 - "$POOL_JSON" "$POOL_ID" "$POOL_NAME" "$TAG" <<'PY'
import json,sys
p=json.loads(sys.argv[1])
if p.get('Id')!=sys.argv[2] or p.get('Name')!=sys.argv[3] or p.get('RunTag')!=sys.argv[4]: raise SystemExit('Pool ID・名前・RunTagが一致しません。停止してください。')
PY
unset POOL_JSON
DOMAIN_JSON="$(aws cognito-idp describe-user-pool-domain --region "$REGION" --domain "$PREFIX" --output json)"
DOMAIN_OWNER="$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("DomainDescription",{}).get("UserPoolId") or "")' <<<"$DOMAIN_JSON")"
unset DOMAIN_JSON
if [[ -n "$DOMAIN_OWNER" && "$DOMAIN_OWNER" != "$POOL_ID" ]]; then echo 'prefix domainが別Poolに属します。停止してください。'; exit 1; fi
aws cognito-idp describe-user-pool-domain --region "$REGION" --domain "$PREFIX" --query 'DomainDescription.{UserPoolId:UserPoolId,Status:Status}' --output table
```

状態ファイルから復元したClient IDと、架空利用者の作成済みフラグを確認します。どちらかを確認できない場合は状態ファイルを残して停止し、学習環境の管理者に既存のUser Pool、Client、利用者の状態を確認してください。

```bash
if [[ -z "$CLIENT_ID" || "$USER_CREATED" != 1 ]]; then
  echo 'Client IDまたは架空利用者の作成状況を確認できません。状態ファイルを残して停止してください。'
  exit 1
fi
```

Client IDが空の場合は推測で補わず、Clientや利用者を作り直したり削除したりしないでください。状態ファイルを残したまま、学習環境の管理者に既存の設定を確認します。Poolとdomainの確認が成功した後は、目的に応じて進めます。

- 後片付けだけをする場合は[片付けの開始位置を決める](#片付けの開始位置を決める)へ進み、`none` を選びます。
- PCで実習を続ける場合は、上の「CloudShellでUser Poolのissuer設定とprefix domainを確認」ブロックへ戻り、Discovery情報を再確認します。架空利用者の作成済みフラグだけでは、演習用パスワードが`Permanent=True`で確定したことを確認できません。中断前にパスワード確定まで成功したか分からない場合は、PCアプリの起動やログインへ進まず、パスワードの値を共有せず、状態ファイルを残して学習環境の管理者に確認してください。確定済みと分かっている場合に限り、Discovery確認後に表示されるPC用3項目とChrome用ユーザー名を使って再開します。

Discovery確認やPool・domainの確認に失敗した場合も停止し、新しい保存先やUser Poolを作りません。

## 参照先

- [Cognito User Pool JWTの検証](https://docs.aws.amazon.com/cognito/latest/developerguide/amazon-cognito-user-pools-using-tokens-verifying-a-jwt.html)
- [認可endpointとPKCE](https://docs.aws.amazon.com/cognito/latest/developerguide/authorization-endpoint.html)
- [token endpoint](https://docs.aws.amazon.com/cognito/latest/developerguide/token-endpoint.html)
- [User Pool issuer形式とDiscovery](https://docs.aws.amazon.com/cognito/latest/developerguide/federation-endpoints.html)
- [User Pool App Client](https://docs.aws.amazon.com/cognito/latest/developerguide/user-pool-settings-client-apps.html)
- [Cognito料金](https://aws.amazon.com/cognito/pricing/)
- [PyJWT 2.15.1](https://pypi.org/project/PyJWT/2.15.1/)
