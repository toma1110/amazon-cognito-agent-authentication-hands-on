# Section 9: 認証・認可の設定差分を切り分ける

この補足教材では、第7章の固定版を使って用意した**専用の1環境だけ**を使います。設定値を一つずつ確認し、拒否された位置と正常に戻った結果を対応づけます。対象は架空データを返す読み取り専用Lambda、専用Gateway、専用Runtime、専用Cognito Poolです。

## 何を確認するか

| 講義 | 確認内容 | 根拠の種類 |
| --- | --- | --- |
| L02 | M2M Client Secretを送らない要求と、正しいSecretでの復帰 | この実習のCognito応答 |
| L02 | 許可Scopeと不足Scopeの結果 | [第33講の公開版で実測済み](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/9df914c9723ef43a4b34d1c01f43cc5c2187f688/sections/s06/l05/README.md#L239-L250)。`faq/status.read` はHTTP 200、`faq/search` はHTTP 403 |
| L03 | 同じPool・Issuer・Scopeの別App ClientがGatewayの`allowedClients`で拒否され、元のClientで成功する | この実習のGateway応答 |
| L04 | Discovery URLとHTTPS schemeの誤りを送信前に拒否する | ローカル入力検査。誤ったURLへ接続せず、資格情報も送りません |
| L05 | RuntimeのIDとARNの使い分け | ローカルguardとAWSの正しいIDによる読み取り照会。誤った識別子はAWSへ送りません |
| L06 | 期限切れトークン、GatewayロールのLambda権限、API入力のguard | 専用Gatewayでの実測とローカル入力検査を区別して記録 |

L04のローカル検査は、CognitoやAgentCoreが誤ったURLを拒否した証拠ではありません。L05は`GetAgentRuntime`を専用Runtime IDで読み、Runtime ARNと照合します。Invoke URLにはARNを使います。別のAPI操作へこの使い分けを一般化しません。

2026-12-08の専用fixtureでL02〜L06を実行した結果は、L02でSecretなしHTTP 400 (`invalid_client`) → 正しいSecretでHTTP 200、L03で対照M2M ClientがGateway HTTP 403・tool error・markerなし → 元ClientがHTTP 200・tool errorなし・`S07_OK`、L04で既知のDiscovery metadata一致と誤入力2種の送信前拒否、L05でARN-as-IDのローカル拒否とRuntime IDによるAWS readback一致でした。L06では同じ5分tokenが期限の約45秒後の18:42:36 JSTにGateway HTTP 403・固定結果なしとなり、同じClientとScopeから取得した新tokenは18:42:37 JSTにHTTP 200・`S07_OK`でした。Gateway roleのLambda許可を外したケースもtool error・固定結果なしとなり、許可を戻した後にHTTP 200・`S07_OK`へ戻りました。API入力の負例は送信前guardが拒否し、AWSへ送信していません。この実行では最初のL06試行がローカル判定で停止したため、Cognito M2M token endpointへの要求は計7回（Secretなし1回、成功6回）でした。通常手順のL02・L03・L06で想定する上限は6回です。これらはその実行の観測であり、未知の環境のHTTP状態を保証するものではありません。

## 使う固定版と対象範囲

第7章の操作案内は[固定版のS07手順書](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/a847005090088ce9c370a4f35860cc05d0b048ad/sections/s07/l03/README.md)を使います。手順1〜3を進め、手順3の作成成功表示を確認したら止めてください。同じ端末の`WORK_DIR`、`SOURCE_DIR`、`state.json`をS09へ引き継ぎます。S09用の環境では、手順4の`test`と手順5の`cleanup`を実行しません。準備が途中で止まった場合はS09へ進まず、手順書の停止時の案内に従ってください。照合・実行するS07コードは[`947cbc7ffed6cdd91a3a519fc7db5b33443b12b5`](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/tree/947cbc7ffed6cdd91a3a519fc7db5b33443b12b5/sections/s07/l03)に固定します。S07を一度最後まで試して片付け済みなら、その環境を再利用せず、S09用に手順1〜3を新しく行います。

AWSの実行対象は`ap-northeast-1`の専用RunTag付き環境だけです。実行前にAWSコンソールで選んだアカウントとCloudShellのSTSアカウントが一致することを確認し、既存Poolや他の利用者の権限は変更しません。Foundation Modelは使いません。

S07手順2で設定した`SOURCE_DIR`はそのまま使います。次の取得ブロックで`S07_DIR`と`S09_DIR`が自動的に設定されます。`WORK_DIR`はS07手順で作成した`/tmp/u5-cog-s07-l03-i601-...`、`EXPECTED_ACCOUNT`はコンソールで選んだ12桁アカウントです。コマンドや記録にアカウント番号を貼りません。

### 第9章教材を取得する（初回と再試行）

初回取得と、取得・展開に失敗した後の再試行では、次の同じブロックを使います。`S09_COMMIT`には検証済みの固定版を設定済みです。講義ページやこの手順書のURLから版番号をコピーして置き換えないでください。初回と失敗後の再試行では、同じ`WORK_DIR`の中に新しい取得先が作られます。S09教材を取得できて`S09_DIR`が設定されたら、このブロックを再実行せず、同じ`WORK_DIR`と`S09_DIR`で次の未実施講義へ進みます。取得先を変えた場合も、実施済みのケースは再実行しません。

S07の固定ソース、CLI、`state.json`、既存のS09取得物はそのまま保持します。失敗した取得先は原因を確認できるよう残します。`S09_DIR`は、S09教材を展開し、S07の固定ソースと専用stateを確認した後でのみ設定します。失敗した場合はAWS操作に進まず、原因を確認してから同じブロックを再実行します。再試行でも前回の取得先は再利用しません。

```bash
S09_COMMIT='96f939fe84cef6aef2d8c2e739d2023b36b9e36c'
if [[ -n "${S09_DIR:-}" ]]; then
  if [[ "$S09_DIR" == "$WORK_DIR"/s09-fetch-*/source/sections/s09 && -f "$S09_DIR/diagnose.py" ]]; then
    printf 'S09_DIRと教材は取得済みです。取得ブロックを再実行せず、次の未実施講義へ進んでください。\n'
  else
    printf '現在の作業ディレクトリに教材を確認できません。取得を重ねず、S09_DIRと作業状態を確認してください。\n' >&2
  fi
else
  unset S09_FETCH_DIR S09_ARCHIVE S09_STAGE S09_LIST
  if [[ "$WORK_DIR" == /tmp/u5-cog-s07-l03-i601-* && -d "$WORK_DIR" &&
      -f "$SOURCE_DIR/integrated_runner.py" && -f "$WORK_DIR/state.json" &&
      "$S09_COMMIT" =~ ^[0-9a-f]{40}$ ]] &&
     S09_FETCH_DIR=$(mktemp -d "$WORK_DIR/s09-fetch-XXXXXX"); then
    S09_ARCHIVE="$S09_FETCH_DIR/source.tar.gz"
    S09_STAGE="$S09_FETCH_DIR/source"
    S09_LIST="$S09_FETCH_DIR/source-files.txt"
    if curl --fail --location --silent --show-error \
       "https://codeload.github.com/toma1110/amazon-cognito-agent-authentication-hands-on/tar.gz/$S09_COMMIT" \
       --output "$S09_ARCHIVE" &&
        tar -tzf "$S09_ARCHIVE" > "$S09_LIST" &&
        awk 'BEGIN {ok=1} {if ($0 ~ /(^|\/)\.\.(\/|$)/) ok=0} END {exit !ok}' "$S09_LIST" &&
        mkdir -m 700 "$S09_STAGE" &&
        tar -xzf "$S09_ARCHIVE" -C "$S09_STAGE" --strip-components=1; then
      S07_DIR="$SOURCE_DIR"
      if [[ -f "$S07_DIR/integrated_runner.py" && -f "$S09_STAGE/sections/s09/diagnose.py" && -f "$WORK_DIR/state.json" ]]; then
        S09_DIR="$S09_STAGE/sections/s09"
        printf '固定S07、S09教材、専用stateを確認しました。\n'
      else
        unset S09_DIR
        printf 'S09教材の展開後確認に失敗しました。AWS操作に進まず、今回の取得先を確認してください: %s\n' "$S09_FETCH_DIR" >&2
      fi
    else
      unset S09_DIR
      printf 'S09教材の取得または展開に失敗しました。S07の作業状態を保持し、原因を確認してください。今回の取得先: %s\n' "$S09_FETCH_DIR" >&2
    fi
  else
    unset S09_DIR
    printf 'S07のWORK_DIR・固定ソース・専用state、またはS09_COMMITを確認してください。取得先は作成していません。\n' >&2
  fi
fi
```

この補足runnerはS07の全12ファイルのGit blob IDを検査し、固定版以外のソースを拒否します。`--work-dir`にはS07の専用`/tmp/u5-cog-s07-l03-i601-...`ディレクトリ、`--s07-dir`には同じ固定版の`sections/s07/l03`を指定します。S07の`state.json`、`outcomes.json`とS09の`s09-state.json`は私有状態です。表示、転記、共有をしないでください。

## L06用に専用M2M Clientを5分へ設定する

期限切れ試験では、作成済みの専用M2M App Clientだけを5分に設定します。既存ClientやPoolは対象にしません。次のPythonは、STS、Pool名・RunTag・Lite tier、Client名・grant・Scopeを確認してから、`UpdateUserPoolClient`の入力shapeに合うDescribe値を保持し、他のtoken期間単位も残して更新します。Secretはメモリ内で比較するだけで、出力や保存をしません。

```bash
"$WORK_DIR/cli/bin/python" - "$WORK_DIR/state.json" "$EXPECTED_ACCOUNT" <<'PY'
import json
import os
import stat
import sys
from pathlib import Path
import boto3

state_path, expected_account = sys.argv[1:]
if len(expected_account) != 12 or not expected_account.isdigit():
    raise SystemExit("正確な12桁の専用学習アカウントを指定してください")
path = Path(state_path)
work = path.parent.resolve(strict=True)
st = path.lstat()
if (path.is_symlink() or not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid()
        or st.st_mode & 0o077 or work.parent != Path("/tmp")
        or not work.name.startswith("u5-cog-s07-l03-i601-")):
    raise SystemExit("S07 stateは所有者だけが読める専用/tmpディレクトリに必要です")
with path.open(encoding="utf-8") as stream:
    state = json.load(stream)
if state.get("region") != "ap-northeast-1" or state.get("account") != expected_account:
    raise SystemExit("S07の私有stateと選択アカウントが一致しません")

session = boto3.Session(region_name="ap-northeast-1")

def aws_call(operation, **kwargs):
    try:
        return operation(**kwargs)
    except Exception as exc:
        error = getattr(exc, "response", {}).get("Error", {}).get("Code")
        if not isinstance(error, str) or not error.replace("_", "").isalnum():
            error = "unclassified"
        raise SystemExit(f"AWS read/update stopped safely: {type(exc).__name__}:{error}") from None

if aws_call(session.client("sts").get_caller_identity).get("Account") != expected_account:
    raise SystemExit("CloudShellのSTSアカウントが一致しません")
cognito = session.client("cognito-idp", region_name="ap-northeast-1")
pool = aws_call(cognito.describe_user_pool, UserPoolId=state["pool_id"])["UserPool"]
if (pool.get("Name") != state.get("pool_name")
        or pool.get("UserPoolTier") != "LITE"
        or pool.get("IssuerConfiguration", {}).get("Type") != "ORIGINAL"
        or pool.get("UserPoolTags", {}).get("Purpose") != "udemy5-i601"
        or pool.get("UserPoolTags", {}).get("RunTag") != state.get("tag")):
    raise SystemExit("専用Lite Poolの所有情報が一致しません")
domain = aws_call(cognito.describe_user_pool_domain, Domain=state["domain_prefix"]).get("DomainDescription", {})
if domain.get("Status") != "ACTIVE" or domain.get("UserPoolId") != state["pool_id"]:
    raise SystemExit("専用domainがACTIVEで、対象Pool所有であることを確認できません")

before = aws_call(cognito.describe_user_pool_client,
    UserPoolId=state["pool_id"], ClientId=state["machine_client_id"]
)["UserPoolClient"]
if (before.get("ClientName") != state.get("machine_client_name")
        or before.get("AllowedOAuthFlows") != ["client_credentials"]
        or set(before.get("AllowedOAuthScopes", [])) != {"faq/status.read"}
        or not isinstance(before.get("ClientSecret"), str)
        or not before["ClientSecret"]):
    raise SystemExit("専用M2M Clientのgrant、Scope、Secretが想定と違います")

shape = cognito.meta.service_model.operation_model("UpdateUserPoolClient").input_shape.members
request = {key: before[key] for key in shape if key in before}
request.update(UserPoolId=state["pool_id"], ClientId=state["machine_client_id"])
units = dict(before.get("TokenValidityUnits", {}))
units["AccessToken"] = "minutes"
if before.get("AccessTokenValidity") != 5 or before.get("TokenValidityUnits", {}).get("AccessToken") != "minutes":
    aws_call(cognito.update_user_pool_client, **{
        **request,
        "AccessTokenValidity": 5,
        "TokenValidityUnits": units,
    })

after = aws_call(cognito.describe_user_pool_client,
    UserPoolId=state["pool_id"], ClientId=state["machine_client_id"]
)["UserPoolClient"]
if after.get("AccessTokenValidity") != 5 or after.get("TokenValidityUnits", {}).get("AccessToken") != "minutes":
    raise SystemExit("5分設定を読み戻せません。以降の試験を止めてください")
for key, value in request.items():
    if key not in {"UserPoolId", "ClientId", "AccessTokenValidity", "TokenValidityUnits"} \
            and after.get(key) != value:
        raise SystemExit("Client設定の別項目が変わりました。以降の試験を止めてください")
for key, value in before.get("TokenValidityUnits", {}).items():
    if key != "AccessToken" and after.get("TokenValidityUnits", {}).get(key) != value:
        raise SystemExit("他のtoken有効期間単位が変わりました。以降の試験を止めてください")
if after.get("ClientSecret") != before.get("ClientSecret"):
    raise SystemExit("専用Client Secretが一致しません。値を表示せず停止してください")
print("S09_DEDICATED_M2M_ACCESS_TTL_5M_AND_CONFIG_INTACT=true")
PY
```

出力が`true`になったあと、読み取りだけで5分設定と元のClient IDを確認します。Secretやtokenの値を表示しないでください。

## ケースを一つずつ実行する

第49〜53講を順に進めます。コマンドは各講義で一度だけ実行し、同時に複数のケースを動かしません。次の講義へ進む前に、画面のJSONで今回の `case` と `observation` を確認します。最後の `case_complete` は実行が終わった印です。その前の行にあるHTTPステータスやエラーの種類、固定結果の有無を各講義の手順と照合してください。

- [第49講（L02）](l02/README.md)
- [第50講（L03）](l03/README.md)
- [第51講（L04）](l04/README.md)
- [第52講（L05）](l05/README.md)
- [第53講（L06）](l06/README.md)

## 想定外の結果と中断時の確認

`SAFE_STOP` が出た、`case_complete` が見当たらない、または結果が説明と違う場合は、次の講義へ進まず、同じコマンドも繰り返しません。完了したか分からないときも同じです。

1. 同じ端末と作業フォルダーを残します。`s09-state.json` の `complete` は実行済み、`started` は開始後に完了が記録されていない状態です。実行中や中断時に残る `s09.lock` を消したり、状態ファイルを書き換えたりしないでください。
2. 画面から講義番号と時刻、最後の `observation`、表示されたHTTPステータスやエラー分類を控えます。状態ファイルにはアカウント番号やクライアントの識別情報も入るため、中身を画面に出したり共有したりしません。トークンやSecretも記録しないでください。
3. 追加のテスト要求は送らず、学習環境の管理者と、どこまで処理が進んだか、専用環境に何が残っているかを確認します。実習をここで終える場合は、実行中の処理がなく、同じ環境だと確認できてから[第59講の片付け手順](../s10/l04/README.md)へ進みます。

## 件数、費用、後片付け

補足runnerが送るCognito M2M token要求は合計6件以下です。L02はSecretなしと正しいSecretの2件、L03は別Clientと元Clientの2件、L06は5分tokenと期限後のtokenの2件です。L02のScope比較は[第33講の公開版に記録した実測](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/9df914c9723ef43a4b34d1c01f43cc5c2187f688/sections/s06/l05/README.md#L239-L250)を参照し、新しいScope要求は送信しません。Gatewayへの要求は固定ケースのみです。予定外の再試行は止め、実行件数と残存状態を再確認してください。

初回検証開始時の概算は**0.10〜0.30米ドル**で、実請求は未確認です。Runtime、Gateway、Lambda、Cognito、Secrets Manager、CloudWatch Logsなどの利用量により変わります。実請求と見積りを区別して記録します。

第53講のケースが終わったら、それ以上AWSへ要求を送らず、[第59講の片付け手順](../s10/l04/README.md)へ進みます。同じアカウント、CloudShell、`WORK_DIR`、`SOURCE_DIR`、`state.json`を使って専用環境を一度だけ片付けてください。S09からS10へ環境を引き継ぐとき、S07手順5のcleanupは重ねて実行しません。S10の片付けが完了し、専用リソースの不在を読み戻した後に作業ファイルを削除します。状態ファイルやCloudShellを先に消さないでください。
