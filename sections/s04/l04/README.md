# S04 L04: 専用User Poolと2種類のApp Client

この演習では架空のFAQアプリ用に、利用者用のPKCE Authorization Codeと無人ジョブ用のClient Credentialsを分け、東京 ap-northeast-1 の専用Poolを使って設定します。実在ユーザーのログイン、認可コード交換、API呼び出しは行いません。

## 開始条件

### 状態保存先を確認する（AWS操作より先）

AWS IAM Identity Centerで指定の学習用アカウントにログインし、東京リージョンでCloudShellのBashを開きます。コンソールのセッションを使うため、アクセスキーの設定や `aws configure`、`aws sso login` は行いません。

**初めてセットアップする場合**は、次のブロックでホームに16 KiBを書き込んで削除できるか確かめます。**すでにセットアップを始めて中断した場合**は、この確認を繰り返さず「中断後の再開と削除」へ進んでください。

```bash
set -euo pipefail
set +x
REGION='ap-northeast-1'
if [[ -n "${UDEMY5_STATE_DIR:-}" ]]; then STATE_DIR="$UDEMY5_STATE_DIR"; else STATE_DIR="$HOME"; fi
STATE_DIR_REAL="$(realpath -e -- "$STATE_DIR")"
CURRENT_UID="$(id -u)"
if [[ "$STATE_DIR_REAL" != "$STATE_DIR" || ! -d "$STATE_DIR_REAL" || -L "$STATE_DIR" || "$(stat -c %u -- "$STATE_DIR_REAL")" != "$CURRENT_UID" ]]; then echo '状態保存先の実体または所有者が一致しません。AWS操作を行わず停止します。'; exit 1; fi
if [[ -n "${UDEMY5_STATE_DIR:-}" ]]; then
  if [[ ! "$STATE_DIR_REAL" =~ ^/tmp/udemy5-state-s04-l04-[[:alnum:]]{6}$ || "$(stat -c %a -- "$STATE_DIR_REAL")" != 700 ]]; then echo '一時状態保存先の名前またはmodeが一致しません。停止します。'; exit 1; fi
elif [[ "$STATE_DIR_REAL" != "$(realpath -e -- "$HOME")" ]]; then echo '既定の状態保存先がCloudShell homeではありません。停止します。'; exit 1; fi
umask 077
WRITE_PROBE="$(mktemp "$STATE_DIR_REAL/.udemy5-write-probe-XXXXXX")" || { echo '書き込みprobeを作れません。AWS操作を行わず停止します。'; exit 1; }
if ! dd if=/dev/zero bs=16384 count=1 status=none | tr '\0' X > "$WRITE_PROBE" || ! python3 -c 'import pathlib,sys; b=pathlib.Path(sys.argv[1]).read_bytes(); assert len(b)==16384 and b==b"X"*16384' "$WRITE_PROBE"; then rm -f -- "$WRITE_PROBE"; echo '状態保存先へ16 KiBを書き込めません。probeだけを削除し停止します。'; exit 1; fi
PROBE_REAL="$(realpath -e -- "$WRITE_PROBE")"
if [[ "$(dirname -- "$PROBE_REAL")" != "$STATE_DIR_REAL" || "$(stat -c %u -- "$PROBE_REAL")" != "$CURRENT_UID" ]]; then rm -f -- "$WRITE_PROBE"; echo 'probeの場所か所有者が一致しません。停止します。'; exit 1; fi
rm -- "$PROBE_REAL"
[[ ! -e "$PROBE_REAL" ]] || { echo 'probeを削除できません。停止します。'; exit 1; }
```

- **エラーが出ずに入力待ちに戻った場合**は、ホームを使います。次の一時ディレクトリ作成を飛ばし、「アカウントとロールの確認」へ進みます。
- **ホームの空き容量不足で書き込めなかった場合**は、確認用ファイルが残っていないことを確かめます。Bashが終了していたらCloudShellを開き直し、まだ演習用リソースを作っていないことを確認します。次のブロックを一度だけ実行して、この演習専用の一時ディレクトリを作ります。
- **それ以外のエラー**は、原因を確認するまで先に進まないでください。

```bash
export UDEMY5_STATE_DIR="$(mktemp -d /tmp/udemy5-state-s04-l04-XXXXXX)"
stat -c '%a %u %n' -- "$UDEMY5_STATE_DIR"
```

**一時ディレクトリを作ったら、同じBashでこの節の最初のブロック（`set -euo pipefail` から）をもう一度実行してください。** これで新しい保存先への書き込みを確認し、セットアップで使う `STATE_DIR_REAL` を設定します。エラーが出たら、別のディレクトリを作り直さずに停止します。

一時保存先を使う場合は、表示されたパスを手元に控え、後片付けが終わるまでCloudShellを閉じないでください。環境が変わると一時ファイルは失われることがあります。作業を中断した場合は「中断後の再開と削除」で同じ保存先を使います。保存先や状態ファイルが見つからなければ、作り直したり推測で削除したりせず、作業日時と止まった手順を学習環境の管理者に伝えてください。認証情報やトークンは共有しません。

### アカウントとロールの確認

1. 今回指定された**学習用アカウント**で作業していることを確認します。既存の本番アカウント、別の受講者のアカウントでは実行しません。
2. 保存先を確認したBashをそのまま使います。
3. CloudShellのBashで次を確認します。表示されるAccountとArnが指定された学習用アカウントとロールであることを確認してください。Account番号やArnをREADME、ログ、チャットへ貼らないでください。

   ```bash
   aws --version
   aws sts get-caller-identity --query '{Account:Account,Arn:Arn}' --output table
   ```

4. すべてのCognito操作を東京 `ap-northeast-1` に限定します。コマンドには毎回 `--region "$REGION"` を付けます。
5. CloudShellを開くには少なくとも `cloudshell:CreateEnvironment`、`cloudshell:CreateSession`、`cloudshell:GetEnvironmentStatus`、`cloudshell:StartEnvironment` が必要です。Cognito側は今回使うCreateUserPool、CreateResourceServer、CreateUserPoolDomain、CreateUserPoolClient、SetUICustomization、DescribeUserPool、DescribeUserPoolDomain、DescribeUserPoolClient、ListUserPools、ListUserPoolClients、DeleteUserPoolDomain、DeleteUserPool。権限セットの管理者はCloudShell権限とCognito Identity Providerの該当操作を確認し、Cognito操作は東京リージョンと対象Poolに制限してください。`CreateUserPool`で新しいPoolを作る権限も必要です。アクセス拒否時は対象外の権限を追加せず、割り当て済みの権限セット管理者へ確認します。
6. `TAG`とdomain prefixは他の利用者と衝突しない値にします。domain prefixが既に使われていたら別のsuffixを選びます。所有者を確認できないdomainを削除しません。

### 費用と作成範囲

作成するのはLiteのUser Pool、Resource Server、`faq-web`と`faq-job`のApp Client、Cognito管理のprefix domainです。実在ユーザーを作らず、SMS、email送信、Lambda trigger、Plus tier、Advanced Security Features、Multi-Region replicationは設定しません。M2M App Clientの作成自体は追加料金なしです。東京の成功したM2M token responseは、2026-12-08確認時点で1回あたり$0.00225でした。実請求額はAWS Billingで確認してください。設定作成時にM2M token要求を繰り返さないでください。

## セットアップ

この手順はCloudShellの**同じBashセッション**で上から実行します。新しい専用Poolを作る前に、ホームに前回実行の状態ファイルがないか確認してください。残っていれば「中断後の再開と削除」で正しい所有Poolを照合し、先にcleanupします。shell trace set -x は使いません。 状態を保存した後にCloudShellのBashが終了した場合は、ログイン済みコンソールからCloudShellを再度開き、状態ファイルを復元してcleanupしてください。状態を照合できないまま新しいTAGで作成を始めないでください。

### 1. 実行変数と再開用ファイル

`TAG`には一意な新しい値が入ります。`STATE_FILE`は事前に書き込み確認した`STATE_DIR`に置き、作成済みresource ID、`STATE_DIR`、復帰用のTAG・設定・一時pathを保存します。secret、token、Account番号、Arnは保存しません。

```bash
set -euo pipefail
set +x
if compgen -G "$STATE_DIR_REAL/udemy5-s04-l04-*.env" > /dev/null || { [[ -n "${UDEMY5_STATE_DIR:-}" ]] && compgen -G "$HOME/udemy5-s04-l04-*.env" > /dev/null; }; then
  echo '前回の状態ファイルがあります。先に対象を照合してcleanupしてください。'
  exit 1
fi
REGION='ap-northeast-1'
TAG="$(date -u +%Y%m%d%H%M%S)-${RANDOM}"
POOL_NAME="udemy5-s04-l04-${TAG}"
USER_POOL_DOMAIN_PREFIX="u5s04-${TAG}"
USER_POOL_DOMAIN="${USER_POOL_DOMAIN_PREFIX}.auth.${REGION}.amazoncognito.com"
RESOURCE_SERVER_ID='faq'
SEARCH_SCOPE='faq/search'
STATUS_SCOPE='faq/status.read'
WEB_CLIENT_ID=''
JOB_CLIENT_ID=''
ISSUER=''
DISCOVERY_URL=''
JWKS_URI=''
STATE_FILE="$STATE_DIR_REAL/udemy5-s04-l04-${TAG}.env"

umask 077
save_state() {
  STATE_TMP="$(mktemp "$STATE_DIR_REAL/.udemy5-s04-state-${TAG}.XXXXXX")" || return 1
  if ! cat >"$STATE_TMP" <<EOF
REGION='$REGION'
TAG='$TAG'
STATE_DIR='$STATE_DIR_REAL'
WORK_DIR='$WORK_DIR'
POOL_NAME='$POOL_NAME'
USER_POOL_ID='$USER_POOL_ID'
USER_POOL_DOMAIN_PREFIX='$USER_POOL_DOMAIN_PREFIX'
USER_POOL_DOMAIN='$USER_POOL_DOMAIN'
WEB_CLIENT_ID='$WEB_CLIENT_ID'
JOB_CLIENT_ID='$JOB_CLIENT_ID'
RESOURCE_SERVER_ID='$RESOURCE_SERVER_ID'
SEARCH_SCOPE='$SEARCH_SCOPE'
STATUS_SCOPE='$STATUS_SCOPE'
ISSUER='$ISSUER'
DISCOVERY_URL='$DISCOVERY_URL'
JWKS_URI='$JWKS_URI'
EOF
  then rm -f -- "$STATE_TMP"; return 1; fi
  if ! chmod 600 "$STATE_TMP" || ! mv -f -- "$STATE_TMP" "$STATE_FILE"; then rm -f -- "$STATE_TMP"; return 1; fi
}

USER_POOL_ID=''
CLIENT_SECRET=''
```

### 2. 空きを確認してUser Poolを作成

認証ドメインの接頭辞を照会します。未使用を示す `None` が返ったときだけ、状態を保存してから専用のUser Poolを作ります。

- **「作成前に停止」と表示された場合**は、今回の状態ファイルはまだありません。接頭辞が使用中なら別の名前が必要です。照会や保存に失敗した場合は、原因を解消してください。新しいBashで保存先とアカウントを確認し、上の手順1からやり直すと、新しい接頭辞が決まります。
- **すでに状態ファイルがある場合や、作成要求を送ったか分からない場合**は、やり直さず「中断後の再開と削除」に進んでください。Pool IDが空でも、ファイルは削除しないでください。

```bash
if [[ -e "$STATE_FILE" || -L "$STATE_FILE" ]]; then
  echo '今回の状態ファイルがあります。作成を繰り返さず、片付けの手順で確認してください。'
  exit 1
fi
if ! DOMAIN_OWNER="$(aws cognito-idp describe-user-pool-domain \
  --region "$REGION" \
  --domain "$USER_POOL_DOMAIN_PREFIX" \
  --query 'DomainDescription.UserPoolId' \
  --output text)" || [[ -z "$DOMAIN_OWNER" ]]; then
  echo '作成前に停止しました。接頭辞の空きを確認できません。照会結果を確認してください。'
  exit 1
fi
if [[ "$DOMAIN_OWNER" != 'None' ]]; then
  echo '作成前に停止しました。この接頭辞は使用中です。'
  exit 1
fi
WORK_DIR="$(mktemp -d "/tmp/udemy5-s04-l04-$TAG.XXXXXX")"
if ! save_state; then
  rmdir -- "$WORK_DIR" || echo '作業用フォルダが残っています。中身を確認してください。'
  echo '作成前に停止しました。状態を保存できません。保存先の容量と書き込み権限を確認してください。'
  exit 1
fi
USER_POOL_ID="$(aws cognito-idp create-user-pool \
  --region "$REGION" \
  --pool-name "$POOL_NAME" \
  --user-pool-tier LITE \
  --deletion-protection INACTIVE \
  --user-pool-tags "Purpose=udemy5-s04-l04,RunTag=$TAG" \
  --query 'UserPool.Id' \
  --output text)"
save_state
```

`DeletionProtection=INACTIVE`はCLIで作成した演習専用Poolを最後に削除するため明示しています。作成後、Pool ID、名前、tier、deletion protection、`RunTag`が状態ファイルの値と一致することを確認します。

```bash
aws cognito-idp describe-user-pool \
  --region "$REGION" \
  --user-pool-id "$USER_POOL_ID" \
  --query 'UserPool.{Id:Id,Name:Name,Tier:UserPoolTier,DeletionProtection:DeletionProtection,RunTag:UserPoolTags.RunTag}' \
  --output table
```

### 3. Resource ServerとScopeを作成

`ScopeName`にはscope名だけを指定します。Identifier `faq` と組み合わさるため、`faq/search`をScopeNameへ入力しません。

```bash
aws cognito-idp create-resource-server \
  --region "$REGION" \
  --user-pool-id "$USER_POOL_ID" \
  --identifier "$RESOURCE_SERVER_ID" \
  --name 'FAQ API fictional' \
  --scopes ScopeName=search,ScopeDescription='FAQ search' ScopeName=status.read,ScopeDescription='Read FAQ update status' \
  --query 'ResourceServer.{Identifier:Identifier,Scopes:Scopes}' \
  --output json
```

出力でScopeNameが `search` と `status.read`、実際に要求するScopeが `faq/search` と `faq/status.read` になることを確認します。

### 4. Cognito prefix domainを作成

この演習では独自domainやACM証明書は作らず、Cognito管理のprefixを使います。prefix domainの作成コマンドはmanaged login version 1（classic UI）を作成します。classic brandingでは `SetUICustomization` でログイン画面のCSSを設定します。状態が `ACTIVE` になるまで通常最大約1分待ち、status照会を繰り返してください。`CREATING`中に作成コマンドを再実行しません。

```bash
aws cognito-idp create-user-pool-domain \
  --region "$REGION" \
  --user-pool-id "$USER_POOL_ID" \
  --domain "$USER_POOL_DOMAIN_PREFIX" \
  --managed-login-version 1 \
  --query '{ManagedLoginVersion:ManagedLoginVersion}' \
  --output json

aws cognito-idp describe-user-pool-domain \
  --region "$REGION" \
  --domain "$USER_POOL_DOMAIN_PREFIX" \
  --query 'DomainDescription.{Status:Status,UserPoolId:UserPoolId,ManagedLoginVersion:ManagedLoginVersion}' \
  --output table
```

返された `UserPoolId` が `USER_POOL_ID` と一致することを確認します。`USER_POOL_DOMAIN`はauthorization/token endpoint用のURLです。OIDC issuerとして使わず、実際のPoolの `IssuerConfiguration` を後続確認で取得します。

### 5. 利用者用App Clientを作成

```bash
WEB_CLIENT_ID="$(aws cognito-idp create-user-pool-client \
  --region "$REGION" \
  --user-pool-id "$USER_POOL_ID" \
  --client-name 'faq-web' \
  --no-generate-secret \
  --supported-identity-providers COGNITO \
  --callback-urls 'https://app.example.invalid/oauth/callback' \
  --allowed-o-auth-flows code \
  --allowed-o-auth-scopes openid email "$SEARCH_SCOPE" \
  --allowed-o-auth-flows-user-pool-client \
  --query 'UserPoolClient.ClientId' \
  --output text)"
save_state
aws cognito-idp set-ui-customization --region "$REGION" --user-pool-id "$USER_POOL_ID" --client-id "$WEB_CLIENT_ID" --css '.banner-customizable { background-color: #f0f0f0; }' --query 'UICustomization.CSSVersion' --output text
```

この時点ではUser Clientのログインや認可コード交換を行いません。後続検証ではPKCE S256のauthorization requestを使い、ログイン画面が表示されるところまでで止めます。Client IDは公開識別子ですが、ユーザー資格情報は入力しません。

### 6. 無人ジョブ用App Clientを作成

AWS CLIの作成応答にはClient Secretが含まれます。以下は応答からClient IDとSecretをBash変数へ読み込み、画面には表示せず、**Client IDだけ**状態ファイルへ保存します。CloudShellセッションを閉じると `CLIENT_SECRET` は失われます。secretをコマンド行、環境ファイル、ログ、画面共有、shell historyへ書きません。`set -x`や応答を表示する `echo` / `cat` を使わないでください。

```bash
JOB_CLIENT_RESULT="$(aws cognito-idp create-user-pool-client \
  --region "$REGION" \
  --user-pool-id "$USER_POOL_ID" \
  --client-name 'faq-job' \
  --generate-secret \
  --access-token-validity 5 \
  --token-validity-units AccessToken=minutes \
  --allowed-o-auth-flows client_credentials \
  --allowed-o-auth-scopes "$STATUS_SCOPE" \
  --allowed-o-auth-flows-user-pool-client \
  --query 'UserPoolClient.{ClientId:ClientId,ClientSecret:ClientSecret}' \
  --output json)"
JOB_CLIENT_ID="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["ClientId"])' <<<"$JOB_CLIENT_RESULT")"
CLIENT_SECRET="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["ClientSecret"])' <<<"$JOB_CLIENT_RESULT")"
unset JOB_CLIENT_RESULT
save_state
if [[ -z "$JOB_CLIENT_ID" || -z "$CLIENT_SECRET" ]]; then
  echo 'Client作成後のIDまたはSecretを取得できません。再作成せず、中断時の手順でClientを照合してください。'
  exit 1
fi
printf 'JOB_CLIENT_ID=%s を状態ファイルへ記録しました。Client Secretは表示・保存していません。\n' "$JOB_CLIENT_ID"
```

`CLIENT_SECRET`は同じBashセッションで後続の検証コードへ**標準入力**から渡し、環境変数や引数にはしません。以下の確認だけを行い、実際のSecretは表示しないでください。

```bash
[[ -n "$CLIENT_SECRET" ]] && echo 'Client Secret is held in this shell session.'
```

### 7. 作成値を照合し、再開用の状態を残す

手順6までと同じBashで、作成時の2つのClient IDを表示し、同じ `USER_POOL_ID` を指定してそれぞれの設定を読み戻します。シークレットは有無だけを表示します。

```bash
printf 'WEB_CLIENT_ID=%s\nJOB_CLIENT_ID=%s\n' "$WEB_CLIENT_ID" "$JOB_CLIENT_ID"

aws cognito-idp describe-user-pool-client \
  --region "$REGION" \
  --user-pool-id "$USER_POOL_ID" \
  --client-id "$WEB_CLIENT_ID" \
  --query 'UserPoolClient.{Name:ClientName,ClientId:ClientId,HasSecret:ClientSecret!=`null`,OAuthEnabled:AllowedOAuthFlowsUserPoolClient,Flows:AllowedOAuthFlows,Scopes:AllowedOAuthScopes,Callbacks:CallbackURLs,Providers:SupportedIdentityProviders}' \
  --output json

aws cognito-idp describe-user-pool-client \
  --region "$REGION" \
  --user-pool-id "$USER_POOL_ID" \
  --client-id "$JOB_CLIENT_ID" \
  --query 'UserPoolClient.{Name:ClientName,ClientId:ClientId,HasSecret:ClientSecret!=`null`,OAuthEnabled:AllowedOAuthFlowsUserPoolClient,Flows:AllowedOAuthFlows,Scopes:AllowedOAuthScopes,AccessTokenValidity:AccessTokenValidity,TokenValidityUnits:TokenValidityUnits}' \
  --output json
```

**照会に失敗したり、応答がなかったりしたら、ここで止めてください。** 先頭の2行が作成時のIDです。続く2つの応答のうち、1つ目を利用者用、2つ目を無人ジョブ用の列と見比べます。`Scopes` は表示順が違っても構いません。余分な値や不足がないことを確認します。

| 表示項目 | 利用者用 | 無人ジョブ用 |
| --- | --- | --- |
| `Name` | `faq-web` | `faq-job` |
| `ClientId` | 手順5で保存した `WEB_CLIENT_ID` と一致 | 手順6で保存した `JOB_CLIENT_ID` と一致 |
| `HasSecret` | `false` | `true` |
| `OAuthEnabled` | `true` | `true` |
| `Flows` | `code` | `client_credentials` |
| `Scopes` | `openid`、`email`、`faq/search` | `faq/status.read` |
| `Callbacks` | `https://app.example.invalid/oauth/callback` | 表示対象外 |
| `Providers` | `COGNITO` | 表示対象外 |
| `AccessTokenValidity` | 表示対象外 | `5` |
| `TokenValidityUnits` の中の `AccessToken` | 表示対象外 | `minutes` |

`Providers` はログインに使える認証元です。利用者用の一覧に `COGNITO` がなければ、手順5でこのUser Poolを認証元に指定したかを確認します。無人ジョブはログイン画面を使いませんが、どちらのクライアントもOAuth 2.0を使うため、`OAuthEnabled` は両方とも `true` です。

**照会できない項目や表と違う値があれば、認可リクエストもトークン要求も送らないでください。** クライアントを作り直さず、[中断後の再開と削除](#中断後の再開と削除)へ進みます。作成時のIDや今回の対象を照合できなければ、削除せずに状態ファイルを残し、学習環境の管理者に相談してください。

`STATE_FILE` には、再開に使うID、スコープ、リージョン、タグ、作業用フォルダーのパスなどを保存しています。シークレットやトークンは保存しません。次の手順ではUser Poolの設定とDiscovery文書から `ISSUER`、`DISCOVERY_URL`、`JWKS_URI` を確かめます。認証ドメインと発行元は別です。

## OIDC Discoveryと利用者用PKCEの確認

IssuerConfiguration.Typeと東京region・Pool IDから期待するissuerを決め、Discoveryのissuerが完全一致することを確認します。TypeがORIGINALなら https://cognito-idp.$REGION.amazonaws.com/$USER_POOL_ID、UPDATEDなら https://issuer-cognito-idp.$REGION.amazonaws.com/$USER_POOL_ID を使います。古いCLI service modelでTypeが欠落している場合は、AWSの現行default ORIGINALを使い、Discovery issuerの完全一致を必須にします。不明なenumや不一致は停止します。Cognitoのprefix domainは認可・token endpoint用で、issuerには使いません。JWKS URIはissuer + /.well-known/jwks.jsonと完全一致することも確認します。

```bash
ISSUER_TYPE="$(aws cognito-idp describe-user-pool \
  --region "$REGION" \
  --user-pool-id "$USER_POOL_ID" \
  --query 'UserPool.IssuerConfiguration.Type' \
  --output text)"
case "$ISSUER_TYPE" in
  ORIGINAL)
    ISSUER="https://cognito-idp.$REGION.amazonaws.com/$USER_POOL_ID"
    ;;
  UPDATED)
    ISSUER="https://issuer-cognito-idp.$REGION.amazonaws.com/$USER_POOL_ID"
    ;;
  None|'')
    ISSUER="https://cognito-idp.$REGION.amazonaws.com/$USER_POOL_ID"
    echo 'IssuerConfiguration.Type is absent from this older CLI model; use the documented default ORIGINAL issuer and require the Discovery issuer to match exactly.'
    ;;
  *)
    echo 'Unknown issuer type; stop without guessing.'
    exit 1
    ;;
esac
DISCOVERY_URL="$ISSUER/.well-known/openid-configuration"
EXPECTED_JWKS_URI="$ISSUER/.well-known/jwks.json"
DISCOVERY_JSON="$(python3 - "$DISCOVERY_URL" <<'PY'
import json, sys
from urllib.request import urlopen
with urlopen(sys.argv[1], timeout=15) as response:
    print(json.dumps(json.load(response)))
PY
)"
DISCOVERY_ISSUER="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["issuer"])' <<<"$DISCOVERY_JSON")"
AUTHORIZATION_ENDPOINT="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["authorization_endpoint"])' <<<"$DISCOVERY_JSON")"
TOKEN_ENDPOINT="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["token_endpoint"])' <<<"$DISCOVERY_JSON")"
JWKS_URI="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["jwks_uri"])' <<<"$DISCOVERY_JSON")"
if [[ "$DISCOVERY_ISSUER" != "$ISSUER" ||
      "$AUTHORIZATION_ENDPOINT" != "https://$USER_POOL_DOMAIN/oauth2/authorize" ||
      "$TOKEN_ENDPOINT" != "https://$USER_POOL_DOMAIN/oauth2/token" ||
      "$JWKS_URI" != "$EXPECTED_JWKS_URI" ]]; then
  echo 'Discoveryのissuer、endpoint、HTTPS JWKS URIがPool設定と一致しません。中断してください。'
  exit 1
fi
printf 'Discovery: issuer/authorize/token/JWKSの関係を確認しました.\n'
```

faq-webに登録済みのcallbackとscopeを使い、ランダムなPKCE verifierからS256 challengeを作ってAuthorization endpointへGETします。Verifierはメモリ上でのみ使い、出力しません。ログイン情報を入力せず、認可コードを交換しません。結果にはHTTP statusだけを表示します。

```bash
AUTH_STATUS="$(python3 - "$USER_POOL_DOMAIN" "$WEB_CLIENT_ID" <<'PY'
import base64, hashlib, secrets, sys
from urllib.parse import urlencode
from http.cookiejar import CookieJar
from urllib.request import build_opener, HTTPCookieProcessor
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse

domain, client_id = sys.argv[1:3]
verifier = secrets.token_urlsafe(48)
challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
params = {
    "response_type": "code",
    "client_id": client_id,
    "redirect_uri": "https://app.example.invalid/oauth/callback",
    "scope": "openid email faq/search",
    "state": secrets.token_urlsafe(24),
    "code_challenge_method": "S256",
    "code_challenge": challenge,
}
url = f"https://{domain}/oauth2/authorize?{urlencode(params)}"
try:
    with build_opener(HTTPCookieProcessor(CookieJar())).open(url, timeout=20) as response:
        final_url = urlparse(response.geturl())
        if response.status == 200 and final_url.hostname == domain and final_url.path.rstrip("/") == "/login":
            print(response.status)
        else:
            print("000")
except HTTPError as error:
    print(error.code)
except URLError:
    print("000")
PY
)"
if [[ "$AUTH_STATUS" != '200' ]]; then
  printf 'Authorization endpoint returned HTTP %s; do not enter credentials or exchange a code.\n' "$AUTH_STATUS"
  exit 1
fi
echo 'Authorization endpoint: HTTP 200; same-domain /login is confirmed only when redirects preserve the cookie; no credentials entered and no code exchanged.'
```

## 無人ジョブ用M2M tokenの発行と検証

faq-jobに許可したscope faq/status.read を完全一致で1回要求します。成功したM2M token responseは料金対象です。HTTP error時はresponse bodyを表示せず、scope設定を照合するまで再送しません。後続のscope不一致確認は、発行済みtokenのclaimをローカルで検査し、新しいtoken要求はしません。

署名検証はCloudShell内の一時venvで行います。依存packageを固定版で導入します。導入失敗時はtoken endpointを呼びません。

```bash
python3 -m venv "$WORK_DIR/venv"
"$WORK_DIR/venv/bin/python" -m pip install --disable-pip-version-check --no-cache-dir \
  'PyJWT==2.15.1' 'cryptography==51.0.1'
"$WORK_DIR/venv/bin/python" -c 'import jwt, cryptography; print("JWT verification dependencies ready.")'
```

[PyJWT 2.15.1](https://pypi.org/project/PyJWT/2.15.1/) · [cryptography 51.0.1](https://pypi.org/project/cryptography/51.0.1/)

次の検証コードを一時ディレクトリへ保存します。Verifierはsecret/tokenをファイルへ書きません。CloudShellの標準入力で受け取るClient Secretは、process argumentやenvironmentに置かず、HTTPS requestのAuthorization headerを組み立てるためにメモリ内だけで使います。

```bash
cat >"$WORK_DIR/verify_m2m.py" <<'PY'
import base64
import json
import os
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

import jwt

def stop(message):
    print(message, file=sys.stderr)
    raise SystemExit(1)

secret = sys.stdin.readline().rstrip("\r\n")
if not secret:
    stop("Client Secret is empty; no token request was made.")

issuer = os.environ["ISSUER"]
discovery_url = os.environ["DISCOVERY_URL"]
expected_domain = "https://" + os.environ["USER_POOL_DOMAIN"]
client_id = os.environ["JOB_CLIENT_ID"]
expected_scope = os.environ["STATUS_SCOPE"]
expected_lifetime = 300

try:
    with urlopen(discovery_url, timeout=15) as response:
        metadata = json.load(response)
except Exception:
    stop("Discovery request failed; details suppressed. No token request was made.")

if metadata.get("issuer") != issuer:
    stop("Discovery issuer does not match the Pool issuer; no token request was made.")

expected_authorize = expected_domain + "/oauth2/authorize"
token_endpoint = expected_domain + "/oauth2/token"
if metadata.get("authorization_endpoint") != expected_authorize:
    stop("Discovery authorization endpoint does not match this Pool domain; no token request was made.")
if metadata.get("token_endpoint") != token_endpoint:
    stop("Discovery token endpoint does not match this Pool domain; no token request was made.")

jwks_uri = metadata.get("jwks_uri", "")
if urlparse(jwks_uri).scheme != "https":
    stop("Discovery did not provide an HTTPS JWKS URI; no token request was made.")

basic = base64.b64encode((client_id + ":" + secret).encode("utf-8")).decode("ascii")
body = urlencode({"grant_type": "client_credentials", "scope": expected_scope}).encode("ascii")
request = Request(
    token_endpoint,
    data=body,
    headers={
        "Authorization": "Basic " + basic,
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json",
    },
    method="POST",
)

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None

try:
    with build_opener(NoRedirect).open(request, timeout=20) as response:
        status = response.status
        response_bytes = response.read()
except HTTPError as error:
    stop(f"Token endpoint returned HTTP {error.code}; response body suppressed. Stop and check allowed scope versus requested scope before any retry.")
except (URLError, TimeoutError, OSError):
    stop("Token request outcome is uncertain; details suppressed. Do not retry until the endpoint state and request outcome are checked.")

if status != 200:
    stop(f"Token endpoint returned HTTP {status}; response body suppressed. Stop and check allowed scope versus requested scope before any retry.")

try:
    response_json = json.loads(response_bytes.decode("utf-8"))
    token = response_json["access_token"]
except Exception:
    stop("Token endpoint returned HTTP 200 but the response lacked a usable token; body suppressed. Do not repeat the request.")

try:
    header = jwt.get_unverified_header(token)
    if header.get("alg") != "RS256" or not header.get("kid"):
        stop("Token header is not the expected RS256/JWKS form; token omitted.")
    signing_key = jwt.PyJWKClient(jwks_uri).get_signing_key_from_jwt(token)
    claims = jwt.decode(
        token,
        signing_key.key,
        algorithms=["RS256"],
        issuer=issuer,
        options={
            "verify_aud": False,
            "require": ["iss", "exp", "iat", "token_use", "client_id", "scope"],
        },
    )
except SystemExit:
    raise
except Exception:
    stop("JWT signature or required claim verification failed; token and exception details suppressed.")

if claims["token_use"] != "access":
    stop("JWT token_use is not access; token omitted.")
if claims["client_id"] != client_id:
    stop("JWT client_id does not match faq-job; token omitted.")
scopes = set(claims["scope"].split())
def require_exact_scope(actual_scopes, expected):
    if actual_scopes != {expected}:
        raise ValueError("scope mismatch")
try:
    require_exact_scope(scopes, expected_scope)
except ValueError:
    stop("JWT scope does not exactly match the requested custom scope; token omitted.")
if claims["exp"] <= int(time.time()) or claims["exp"] - claims["iat"] != expected_lifetime:
    stop("JWT expiry or configured 300-second lifetime check failed; token omitted.")

wrong_expected_scope = "faq/not-the-requested-scope"
try:
    require_exact_scope(scopes, wrong_expected_scope)
except ValueError:
    print("Local negative check: wrong expected scope is rejected; no second token request.")
else:
    stop("Local negative scope test unexpectedly passed.")
print("Token endpoint: HTTP 200 (access token omitted).")
print("JWKS: matching kid selected; RS256 signature and issuer verified.")
print("Claims: token_use, client_id, requested scope, exp, iat and 300-second lifetime verified.")
PY
chmod 600 "$WORK_DIR/verify_m2m.py"
```

CLIENT_SECRETはセットアップ応答からBash変数に入ったままの値を、次のコマンドのstdinだけに渡します。コマンドの標準出力にsecret/tokenは含まれません。HTTP errorならresponse bodyを保存・表示しません。NoRedirectでHTTP redirect後の意図しない再POSTを防ぎます。成功し、署名とclaimをすべて検証できたらsecretを消します。

```bash
set +x
if printf '%s\n' "$CLIENT_SECRET" | \
  REGION="$REGION" USER_POOL_ID="$USER_POOL_ID" USER_POOL_DOMAIN="$USER_POOL_DOMAIN" \
  JOB_CLIENT_ID="$JOB_CLIENT_ID" STATUS_SCOPE="$STATUS_SCOPE" \
  ISSUER="$ISSUER" DISCOVERY_URL="$DISCOVERY_URL" \
  "$WORK_DIR/venv/bin/python" "$WORK_DIR/verify_m2m.py"; then
  unset CLIENT_SECRET
  echo 'M2M token signature and claim checks passed.'
else
  VERIFY_STATUS=$?
  unset CLIENT_SECRET
  printf 'Verification failed with status %s. Do not retry; this CloudShell session remains available for cleanup.\n' "$VERIFY_STATUS"
fi
```

このコードはtokenやclaimの値、Client Secretを表示・保存しません。verification processが失敗または応答結果が不明なら、成功要求を重ねず、担当者へ状況とHTTP statusだけを伝えてください。検証結果が不明な場合はM2M要求を再送しません。中断後のcleanupで専用Poolの状態を確認し、完了した操作を記録します。

## 中断後の再開と削除

### 状態を復元して対象を照合

中断後は実習の途中から検証を続けず、保存した状態を読み戻して、今回作成したリソースだけを照合して片付けます。状態ファイルにクライアントシークレットは保存していません。書き込み確認や一時ディレクトリの作成は繰り返しません。

- **ホームに保存した場合**は、`UDEMY5_STATE_DIR` を設定していない状態で次のブロックを実行します。
- **一時ディレクトリに保存し、同じCloudShell環境でBashを開き直した場合**は、次のブロックの前に `export UDEMY5_STATE_DIR='/tmp/udemy5-state-s04-l04-XXXXXX'` を実行します。`XXXXXX` は作成時に控えたパスの末尾6文字に置き換えてください。すでに同じ保存先を指定している場合は、そのまま次に進みます。

記録したパスが分からない場合、保存先や状態ファイルが見つからない場合、対象の照合ができない場合は、作成や削除を行わずに停止し、学習環境の管理者に相談してください。

```bash
set -euo pipefail
set +x
if [[ -n "${UDEMY5_STATE_DIR:-}" ]]; then STATE_DIR="$UDEMY5_STATE_DIR"; else STATE_DIR="$HOME"; fi
STATE_DIR_REAL="$(realpath -e -- "$STATE_DIR")"
if [[ "$STATE_DIR_REAL" != "$STATE_DIR" || -L "$STATE_DIR" || "$(stat -c %u -- "$STATE_DIR_REAL")" != "$(id -u)" ]]; then echo '状態保存先を確認できません。AWS操作を行わず停止します。'; exit 1; fi
if [[ -n "${UDEMY5_STATE_DIR:-}" ]]; then [[ "$STATE_DIR_REAL" =~ ^/tmp/udemy5-state-s04-l04-[[:alnum:]]{6}$ && "$(stat -c %a -- "$STATE_DIR_REAL")" == 700 ]] || { echo '一時状態保存先を確認できません。停止します。'; exit 1; }; else [[ "$STATE_DIR_REAL" == "$(realpath -e -- "$HOME")" ]] || { echo 'home pathが一致しません。停止します。'; exit 1; }; fi
mapfile -t STATE_CANDIDATES < <(find "$STATE_DIR_REAL" -maxdepth 1 -type f -name 'udemy5-s04-l04-*.env' -print)
if [[ "${#STATE_CANDIDATES[@]}" -eq 0 ]]; then echo '状態ファイルがありません。新規作成せず停止します。'; exit 1; fi
ls -l -- "${STATE_CANDIDATES[@]}"
read -r -p '今回の状態ファイルのパスを入力してください: ' STATE_FILE
STATE_FILE_REAL="$(realpath -e -- "$STATE_FILE")"
if [[ "$(dirname -- "$STATE_FILE_REAL")" != "$STATE_DIR_REAL" || ! -f "$STATE_FILE_REAL" || -L "$STATE_FILE" || "$(stat -c %a -- "$STATE_FILE_REAL")" != 600 || "$(stat -c %u -- "$STATE_FILE_REAL")" != "$(id -u)" || ! "$(basename -- "$STATE_FILE_REAL")" =~ ^udemy5-s04-l04-[0-9]{14}-[0-9]{1,5}\.env$ ]]; then echo '状態ファイルのpath、所有者、modeが一致しません。sourceせず停止します。'; exit 1; fi
STATE_FILE="$STATE_FILE_REAL"
STATE_DIR="$STATE_DIR_REAL"
source "$STATE_FILE"
if [[ ! "$TAG" =~ ^[0-9]{14}-[0-9]{1,5}$ || "$STATE_FILE" != "$STATE_DIR_REAL/udemy5-s04-l04-$TAG.env" || "$STATE_DIR" != "$STATE_DIR_REAL" ]]; then echo "State file does not match its recorded TAG or directory."; exit 1; fi
if [[ ! "$WORK_DIR" =~ ^/tmp/udemy5-s04-l04-$TAG\.[[:alnum:]]{6}$ ]]; then echo "State file WORK_DIR does not match its recorded TAG."; exit 1; fi
aws sts get-caller-identity --query '{Account:Account,Arn:Arn}' --output table
if [[ "$REGION" != 'ap-northeast-1' ]]; then echo 'State region is not the expected Tokyo region.'; exit 1; fi
if [[ "$POOL_NAME" != "udemy5-s04-l04-$TAG" || "$USER_POOL_DOMAIN_PREFIX" != "u5s04-$TAG" ]]; then
  echo 'Pool名またはdomainの接頭辞が今回のTAGと一致しません。状態ファイルを残して停止します。'
  exit 1
fi
if [[ -n "$USER_POOL_ID" && ! "$USER_POOL_ID" =~ ^${REGION}_[[:alnum:]]+$ ]]; then echo 'State Pool ID does not match its recorded region.'; exit 1; fi
printf 'Pool ID=%s  Pool名=%s  domainの接頭辞=%s\n' "${USER_POOL_ID:-未保存}" "$POOL_NAME" "$USER_POOL_DOMAIN_PREFIX"
```

表示されたアカウントとロールが実習時と同じで、今回の状態ファイルを選んだことを確認します。確認できない場合は、ファイルを残して停止します。

- **User Poolの削除を送信した後**（応答を受け取れなかった場合も含む）は、表示されたPool IDが削除直前に確認したIDと一致する場合だけ、[残存確認](#残存確認)へ進みます。この下の照合や削除は飛ばします。IDが未保存、または一致を確認できない場合は停止します。
- **User Poolの削除をまだ送信していない場合**は、次の「削除前の照合」に進みます。認証domainだけを外した場合もこちらです。
- どこまで操作したか分からない場合は、状態ファイルを残して停止し、学習環境の管理者に相談してください。

### 削除前の照合

Pool IDが表示された場合は、次のブロックで実際の設定を確認します。「未保存」と表示された場合だけ、このブロックを飛ばして[作成途中でPool IDが未保存の場合](#作成途中でpool-idが未保存の場合)へ進みます。

```bash
if [[ -z "$USER_POOL_ID" ]]; then echo 'IDが未保存です。IDを復旧する手順を確認してください。'; exit 1; fi
aws cognito-idp describe-user-pool \
  --region "$REGION" \
  --user-pool-id "$USER_POOL_ID" \
  --query 'UserPool.{Id:Id,Name:Name,Tier:UserPoolTier,DeletionProtection:DeletionProtection,RunTag:UserPoolTags.RunTag}' \
  --output table
aws cognito-idp describe-user-pool-domain \
  --region "$REGION" \
  --domain "$USER_POOL_DOMAIN_PREFIX" \
  --query 'DomainDescription.{Status:Status,UserPoolId:UserPoolId}' \
  --output table
```

Pool ID・名前・RunTag・リージョンが状態ファイルと一致しない場合、domainの所有Pool IDが異なる場合、照会に失敗した場合は削除せず停止します。対象が一致し、domainがこのPoolのものか未登録なら、[認証domainを外して専用Poolを削除](#認証domainを外して専用poolを削除)へ進みます。

### 作成途中でPool IDが未保存の場合

作成応答を受け取る前に中断し、IDが未保存のときだけ実行します。候補がない場合や複数ある場合はIDを入力せず、Ctrl+Cで中止します。

AWS CLIは既定でNextTokenを使って全ページを取得するため、`--no-paginate`を追加しないでください。途中ページから手動で確認する場合は、応答のNextTokenをCLIの`--starting-token`へ渡して続きも取得します。候補が1件のときは、DescribeUserPoolで`Id`、期待するPool名、作成時の`RunTag`を照合します。名前だけで削除対象を決めず、IDとタグが今回の`POOL_NAME` / `TAG`に一致するまで削除しません。タグが一致しない場合や所有者が不明な場合は停止します。

```bash
aws cognito-idp list-user-pools \
  --region "$REGION" \
  --max-results 60 \
  --query "UserPools[?Name=='$POOL_NAME'].[Id,Name]" \
  --output table

read -r -p '一致候補のPool IDを入力してください: ' CANDIDATE_USER_POOL_ID
if [[ "$REGION" != 'ap-northeast-1' || "$POOL_NAME" != "udemy5-s04-l04-$TAG" || ! "$CANDIDATE_USER_POOL_ID" =~ ^${REGION}_[[:alnum:]]+$ ]]; then
  echo 'Candidate region, ID format, Pool name, or TAG is invalid; state was not changed.'
  exit 1
fi
CANDIDATE_JSON="$(aws cognito-idp describe-user-pool \
  --region "$REGION" \
  --user-pool-id "$CANDIDATE_USER_POOL_ID" \
  --query 'UserPool.{Id:Id,Name:Name,RunTag:UserPoolTags.RunTag}' \
  --output json)" || { echo 'Candidate Pool could not be described; state was not changed.'; exit 1; }
read -r ACTUAL_ID ACTUAL_NAME ACTUAL_TAG < <(
  python3 -c 'import json,sys; x=json.load(sys.stdin); print(x.get("Id", ""), x.get("Name", ""), x.get("RunTag", ""))' <<<"$CANDIDATE_JSON"
)
unset CANDIDATE_JSON
if [[ "$ACTUAL_ID" != "$CANDIDATE_USER_POOL_ID" || "$ACTUAL_NAME" != "$POOL_NAME" || "$ACTUAL_TAG" != "$TAG" ]]; then
  echo 'Candidate ID, Pool name, and RunTag did not all match; state was not changed.'
  exit 1
fi
python3 - "$STATE_FILE" "$CANDIDATE_USER_POOL_ID" <<'PY'
import os, stat, sys, tempfile
path, candidate = sys.argv[1:]
with open(path, "rb") as f:
    data = f.read()
if stat.S_IMODE(os.stat(path).st_mode) != 0o600:
    raise SystemExit("State file mode changed; refusing recovery.")
old = b"USER_POOL_ID=''\n"
if data.count(old) != 1:
    raise SystemExit("State file must contain exactly one blank USER_POOL_ID row; refusing recovery.")
updated = data.replace(old, ("USER_POOL_ID='" + candidate + "'\n").encode(), 1)
fd, temp = tempfile.mkstemp(prefix=".udemy5-state-", dir=os.path.dirname(path))
try:
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(updated)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)
finally:
    if os.path.exists(temp):
        os.unlink(temp)
PY
USER_POOL_ID="$CANDIDATE_USER_POOL_ID"
unset CANDIDATE_USER_POOL_ID
aws cognito-idp describe-user-pool \
  --region "$REGION" \
  --user-pool-id "$USER_POOL_ID" \
  --query 'UserPool.{Id:Id,Name:Name,Tier:UserPoolTier,DeletionProtection:DeletionProtection,RunTag:UserPoolTags.RunTag}' \
  --output table
aws cognito-idp describe-user-pool-domain \
  --region "$REGION" \
  --domain "$USER_POOL_DOMAIN_PREFIX" \
  --query 'DomainDescription.{Status:Status,UserPoolId:UserPoolId}' \
  --output table
```

### 認証domainを外して専用Poolを削除

受講作業と後続の確認を終えた後、domain prefixの所有Poolを照会します。別PoolのIDが返った場合や照会できない場合は止めます。削除要求後にdomainが `DELETING` の間は要求を繰り返さず、照会で完了を待ちます。

```bash
DOMAIN_JSON="$(aws cognito-idp describe-user-pool-domain \
  --region "$REGION" \
  --domain "$USER_POOL_DOMAIN_PREFIX" \
  --output json)" || { echo 'domainの所有者を照会できません。削除を中止します。'; exit 1; }
DOMAIN_OWNER="$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("DomainDescription",{}).get("UserPoolId") or "")' <<<"$DOMAIN_JSON")"
DOMAIN_STATUS="$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("DomainDescription",{}).get("Status") or "")' <<<"$DOMAIN_JSON")"
unset DOMAIN_JSON

if [[ -n "$DOMAIN_OWNER" && "$DOMAIN_OWNER" != "$USER_POOL_ID" ]]; then
  echo 'このprefixは別Poolに属します。削除を中止しました。'
  exit 1
elif [[ "$DOMAIN_STATUS" == 'DELETING' ]]; then
  echo 'domainはDELETINGです。削除を再送せず、DescribeUserPoolDomainの照会だけで完了を待ちます。'
  exit 1
elif [[ "$DOMAIN_STATUS" == 'CREATING' || "$DOMAIN_STATUS" == 'UPDATING' ]]; then
  echo 'domainは作成または更新中です。削除せず、状態を照会して確認します。'
  exit 1
elif [[ "$DOMAIN_OWNER" == "$USER_POOL_ID" && ( "$DOMAIN_STATUS" == 'ACTIVE' || "$DOMAIN_STATUS" == 'FAILED' ) ]]; then
  aws cognito-idp delete-user-pool-domain \
    --region "$REGION" \
    --user-pool-id "$USER_POOL_ID" \
    --domain "$USER_POOL_DOMAIN_PREFIX"
elif [[ -z "$DOMAIN_OWNER" && ( -z "$DOMAIN_STATUS" || "$DOMAIN_STATUS" == 'None' ) ]]; then
  echo 'prefix domainは既に未登録です。'
else
  echo 'domainの所有者または状態が予期しない値です。削除を中止します。'
  exit 1
fi

aws cognito-idp describe-user-pool-domain \
  --region "$REGION" \
  --domain "$USER_POOL_DOMAIN_PREFIX" \
  --output json
```

照会結果でdomainにPool IDが紐付いていないことを確認します。`DELETING`の間は待ってから再照会します。別PoolのIDが返ったら先へ進みません。

次の確認関数は、削除直前に `USER_POOL_ID`、Pool名、`RunTag`、東京region、deletion protectionの状態、domainの未登録を照合します。Describeの失敗は「削除済み」ではなく、対象を安全に確認できなかった状態として止めます。

```bash
check_target_before_pool_delete() {
  [[ "$REGION" == 'ap-northeast-1' ]] || return 1

  POOL_JSON="$(aws cognito-idp describe-user-pool \
    --region "$REGION" \
    --user-pool-id "$USER_POOL_ID" \
    --query 'UserPool.{Id:Id,Name:Name,RunTag:UserPoolTags.RunTag,DeletionProtection:DeletionProtection}' \
    --output json)" || return 1
  read -r ACTUAL_ID ACTUAL_NAME ACTUAL_TAG ACTUAL_PROTECTION < <(
    python3 -c 'import json,sys; x=json.load(sys.stdin); print(x.get("Id", ""), x.get("Name", ""), x.get("RunTag", ""), x.get("DeletionProtection", ""))' <<<"$POOL_JSON"
  )
  unset POOL_JSON
  [[ "$ACTUAL_ID" == "$USER_POOL_ID" && "$ACTUAL_NAME" == "$POOL_NAME" && "$ACTUAL_TAG" == "$TAG" && "$ACTUAL_PROTECTION" == 'INACTIVE' ]] || return 1

  DOMAIN_JSON="$(aws cognito-idp describe-user-pool-domain \
    --region "$REGION" \
    --domain "$USER_POOL_DOMAIN_PREFIX" \
    --output json)" || return 1
  DOMAIN_OWNER="$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("DomainDescription",{}).get("UserPoolId") or "")' <<<"$DOMAIN_JSON")"
  unset DOMAIN_JSON
  [[ -z "$DOMAIN_OWNER" ]]
}

read -r -p "削除する専用PoolのIDを再入力してください ($USER_POOL_ID): " CONFIRM_POOL_ID
if [[ "$CONFIRM_POOL_ID" != "$USER_POOL_ID" ]] || ! check_target_before_pool_delete; then
  echo '対象確認に失敗しました。削除を中止しました。'
  exit 1
fi

aws cognito-idp delete-user-pool \
  --region "$REGION" \
  --user-pool-id "$USER_POOL_ID"
```

`DeleteUserPool`により、そのPool内のApp Client、Resource Server、ほかの子設定も削除されます。削除Poolはすぐにアカウント上で非表示・非稼働となり、AWS内部の最終削除処理は14日後に始まります。

### 残存確認

削除コマンドの応答だけで完了とはしません。User Poolの照会が成功した場合は残存しています。照会が失敗しても、`ResourceNotFoundException`だけを「Poolが見つからない」と解釈し、AccessDenied、通信エラー、別のエラーは未確認として扱います。domainも `DescribeUserPoolDomain` で所有Poolが返らないことを確認します。Poolやdomainが残っている場合、または照会ができず結果が「未確認」の場合は、削除を再送せず、状態ファイルを残して学習環境の管理者に相談します。

```bash
if [[ -z "$USER_POOL_ID" ]]; then echo 'IDが未保存です。状態ファイルを残して停止します。'; exit 1; fi
set +e
POOL_AFTER_DELETE="$(aws cognito-idp describe-user-pool \
  --region "$REGION" \
  --user-pool-id "$USER_POOL_ID" \
  --query 'UserPool.Id' \
  --output text 2>&1)"
POOL_STATUS=$?
set -e
if [[ "$POOL_STATUS" -eq 0 ]]; then
  echo 'User Poolが残っています。削除を再送せず、状態ファイルを残して学習環境の管理者に相談してください。'
  exit 1
elif [[ "$POOL_AFTER_DELETE" == *'ResourceNotFoundException'* ]]; then
  echo '対象User PoolのResourceNotFoundExceptionを確認しました。'
else
  echo 'User Poolの残存を確認できません。状態ファイルを残してください。'
  exit 1
fi
unset POOL_AFTER_DELETE

set +e
DOMAIN_AFTER_DELETE="$(aws cognito-idp describe-user-pool-domain \
  --region "$REGION" \
  --domain "$USER_POOL_DOMAIN_PREFIX" \
  --output json 2>&1)"
DOMAIN_STATUS=$?
set -e
if [[ "$DOMAIN_STATUS" -eq 0 ]]; then
  DOMAIN_OWNER="$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("DomainDescription",{}).get("UserPoolId") or "")' <<<"$DOMAIN_AFTER_DELETE")" || exit 1
  if [[ -n "$DOMAIN_OWNER" ]]; then
    echo 'domainが残っています。状態ファイルを残してください。'
    exit 1
  fi
elif [[ "$DOMAIN_AFTER_DELETE" == *'ResourceNotFoundException'* ]]; then
  echo 'domainのResourceNotFoundExceptionを確認しました。'
else
  echo 'domainの残存を確認できません。状態ファイルを残してください。'
  exit 1
fi
unset DOMAIN_AFTER_DELETE
echo '対象Poolとprefix domainの残存なしを確認しました。'
```

「対象Poolとprefix domainの残存なしを確認しました。」と表示された場合だけ、次のブロックで作業用の一時ディレクトリと、ホームまたは一時保存先にある今回の状態ファイルを削除します。先に状態ファイルにシークレットやトークンが含まれていないことを確認してください。削除が終わったら、自分が実習用に開いたCloudShellのセッションだけを閉じます。

```bash
unset CLIENT_SECRET JOB_CLIENT_RESULT
if [[ "$TAG" =~ ^[0-9]{14}-[0-9]{1,5}$ && "$WORK_DIR" =~ ^/tmp/udemy5-s04-l04-$TAG\.[[:alnum:]]{6}$ && ( -e "$WORK_DIR" || -L "$WORK_DIR" ) ]]; then
  if [[ -L "$WORK_DIR" || ! -d "$WORK_DIR" ]]; then
    echo '一時ディレクトリが通常のdirectoryではありません。削除を中止します。'
    exit 1
  fi
  WORK_DIR_REAL="$(realpath -e -- "$WORK_DIR")"
  OWNER_UID="$(stat -c %u -- "$WORK_DIR_REAL")"
  CURRENT_UID="$(id -u)"
  if [[ "$WORK_DIR_REAL" != /tmp/udemy5-s04-l04-"$TAG".* || "$OWNER_UID" != "$CURRENT_UID" || ! "$WORK_DIR_REAL" =~ ^/tmp/udemy5-s04-l04-[0-9]{14}-[0-9]{1,5}\.[[:alnum:]]{6}$ ]]; then
    echo '一時ディレクトリが今回の/tmp pathと所有者に一致しません。削除を中止します。'
    exit 1
  fi
  rm -rf -- "$WORK_DIR_REAL"
fi
STATE_FILE_REAL="$(realpath -e -- "$STATE_FILE")"
if [[ -n "${UDEMY5_STATE_DIR:-}" ]]; then
  if [[ "$STATE_DIR_REAL" != /tmp/udemy5-state-s04-l04-* || "$(stat -c %u -- "$STATE_DIR_REAL")" != "$(id -u)" || "$(stat -c %a -- "$STATE_DIR_REAL")" != 700 ]]; then echo '一時状態保存先のpath、所有者、modeが一致しません。残したまま停止します。'; exit 1; fi
fi
if [[ "$(dirname -- "$STATE_FILE_REAL")" != "$STATE_DIR_REAL" || -L "$STATE_FILE" || "$(stat -c %u -- "$STATE_FILE_REAL")" != "$(id -u)" || "$(stat -c %a -- "$STATE_FILE_REAL")" != 600 ]]; then echo '状態ファイルのpath、所有者、modeが一致しません。削除せず停止します。'; exit 1; fi
rm -- "$STATE_FILE_REAL"
if [[ -n "${UDEMY5_STATE_DIR:-}" ]]; then rmdir -- "$STATE_DIR_REAL"; fi
```

## 参照したAWS仕様

- [CreateUserPool — AWS CLI](https://docs.aws.amazon.com/cli/latest/reference/cognito-idp/create-user-pool.html)
- [CreateResourceServer — AWS CLI](https://docs.aws.amazon.com/cli/latest/reference/cognito-idp/create-resource-server.html)
- [CreateUserPoolDomain — AWS CLI](https://docs.aws.amazon.com/cli/latest/reference/cognito-idp/create-user-pool-domain.html)
- [CreateUserPoolClient — AWS CLI](https://docs.aws.amazon.com/cli/latest/reference/cognito-idp/create-user-pool-client.html)
- [DescribeUserPoolDomain / DeleteUserPoolDomain / DeleteUserPool — AWS CLI](https://docs.aws.amazon.com/cli/latest/reference/cognito-idp/index.html)
- [DeleteUserPool — AWS CLI](https://docs.aws.amazon.com/cli/latest/reference/cognito-idp/delete-user-pool.html)
- [User pool deletion protection](https://docs.aws.amazon.com/cognito/latest/developerguide/user-pool-settings-deletion-protection.html)
- [Cognito User Pool app client settings](https://docs.aws.amazon.com/cognito/latest/developerguide/user-pool-settings-client-apps.html)
- [Managing AWS CloudShell access with IAM policies](https://docs.aws.amazon.com/cloudshell/latest/userguide/sec-auth-with-identities.html)
- [Cognito OAuth 2.0 grants and issuer formats](https://docs.aws.amazon.com/cognito/latest/developerguide/federation-endpoints.html)
- [Cognito authorization endpoint](https://docs.aws.amazon.com/cognito/latest/developerguide/authorization-endpoint.html)
- [Cognito token endpoint](https://docs.aws.amazon.com/cognito/latest/developerguide/token-endpoint.html)
- [Cognito Resource Server scopes](https://docs.aws.amazon.com/cognito/latest/developerguide/cognito-user-pools-define-resource-servers.html)
- [Cognito access tokens](https://docs.aws.amazon.com/cognito/latest/developerguide/amazon-cognito-user-pools-using-the-access-token.html)
