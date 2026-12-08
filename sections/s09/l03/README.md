# L03: GatewayのallowedClientsを照合する

Gatewayが許可するApp Clientと、tokenを発行したApp Clientが一致しているかを確認します。同じPool、同じIssuer、同じ`faq/status.read` Scope、同じ`client_credentials` grantを持つ対照Clientを専用Pool内に1つだけ作ります。変えるのはClient IDです。

## 実行

共通の[`sections/s09/README.md`](../README.md)でS07 fixtureとAWS readbackを確認してから、次のコマンドを1回だけ実行します。

```bash
"$WORK_DIR/cli/bin/python" "$S09_DIR/diagnose.py" --account "$EXPECTED_ACCOUNT" \
  --work-dir "$WORK_DIR" --s07-dir "$S07_DIR" l03
```

runnerはGatewayの`allowedClients`が元のS07 M2M Clientだけを許可することを読み戻し、対照Clientを同じScopeで作成します。対照Client IDのtokenはGatewayで拒否され、元Client IDのtokenは同じGateway toolで通ることを確認します。Client ID、Secret、token値は出力・保存しません。

対照ClientのIDだけが私有の`$WORK_DIR/s09-state.json`へ記録されます。対照Clientは実習終了まで残し、S07の通常cleanupで専用Poolと一緒に削除します。L03が完了したら再実行しません。
