# L06: 期限切れとLambda実行権限を区別する

L06は、専用M2M Clientの5分token、Gatewayの専用Lambda呼び出し権限、ローカルのAPI入力guardを使います。1つのプロセス内でtokenをメモリだけに保持し、期限後の拒否を確認してから新しいtokenで成功へ戻します。

## 実行前

共通[README](../README.md)の手順で、専用PoolとClientの所有を確認し、専用M2M Clientだけを5分へ設定して設定を読み戻します。アクセスtoken以外の有効期間単位と、他のClient設定が維持されたことも確かめてください。既に5分なら更新要求は送信しません。

実習中は固定の読み取りtoolだけを使います。API入力の負例 `{}` はrunnerの送信前guardで拒否し、AWSへ送信しません。正しい`record_id`だけをGatewayへ送り、ローカル検査とAWS応答を別々に記録します。

## 実行

L06は専用環境で一度だけ実行します。`s09-state.json`にL06が完了済みと記録されている場合や、中断ロック・`started`状態が残る場合は、次のコマンドを再実行せず共通READMEの確認手順に従います。

```bash
"$WORK_DIR/cli/bin/python" "$S09_DIR/diagnose.py" --account "$EXPECTED_ACCOUNT" \
  --work-dir "$WORK_DIR" --s07-dir "$S07_DIR" l06
```

runnerは、まず正しい専用M2M tokenでGatewayの成功を確認します。次に、そのGatewayの専用IAM roleにある**対象Lambda 1個だけ**へのinline許可を読み戻して一時的に外し、tool-levelの失敗を観測して、`finally`で元と同じpolicyを戻します。元policyと所有タグを再度読み戻し、14秒待って正常結果へ戻ったことを確認します。許可を戻せない、readbackが違う、または応答が想定と異なる場合は追加操作を止め、私有stateを保持します。

期限試験では、同じ5分tokenをIAMケースと入力guard確認にも使い、`exp`の45秒後まで最大6分待ちます。期限後に同じtokenを1回だけ送り、401または403と固定markerなしを確認します。その後、新しい専用tokenを1回発行し、同じGateway toolで成功を確認します。token値やclaimsは表示・保存しません。

2026-12-08の専用fixtureでは、同じ5分tokenを有効期限の約45秒後に使うと18:42:36 JSTにGateway HTTP 403・固定結果なしでした。同じClientとScopeで新しく取得したtokenでは18:42:37 JSTにHTTP 200・`S07_OK`を確認しました。この実行のGateway IAM対照では、許可を外した間はHTTP 200でもtool error・固定結果なしとなり、元の許可を読み戻した後はHTTP 200・`S07_OK`に戻りました。API入力の負例は送信前guardが拒否したため、AWS応答はありません。これは専用fixtureでの一回の観測です。

専用fixture全体のtoken endpoint要求は7回でした（Secretなし1回、成功6回）。通常のL02・L03・L06手順の上限は6回です。今回は初回L06試行が正常対照のローカル判定で停止した後、修正版でL06を再実行したため、成功token要求が1回増えました。これはAWS応答の再試行ではありません。

API入力の`{}`は送信しないため、Cognito・Gateway・Lambdaがその入力を拒否した証拠ではありません。確認できるのはこのrunnerのローカルguardと、正しい入力でのGateway成功です。

L06が終わったら追加要求を送らず、[S10 L04の片付け手順](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/973ce37a0974b85c04300de4d7733979e1a4ad27/sections/s10/l04/README.md)に進みます。同じ環境でS07手順5の`cleanup`は実行しません。
