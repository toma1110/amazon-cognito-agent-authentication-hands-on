# L03: GatewayのallowedClientsを照合する

Gatewayが許可するApp Clientと、tokenを発行したApp Clientが一致しているかを確認します。同じPool、同じIssuer、同じ`faq/status.read` Scope、同じ`client_credentials` grantを持つ対照Clientを専用Pool内に1つだけ作ります。変えるのはClient IDです。

## 実行

[共通手順](../README.md)で準備した専用環境をそのまま引き継ぎます。L03が未完了の場合に限り、次のコマンドを一度だけ実行します。`s09-state.json`にL03が完了済みと記録されている場合や、中断ロック・`started`状態が残る場合は再実行せず、共通READMEの確認手順に従います。

```bash
"$WORK_DIR/cli/bin/python" "$S09_DIR/diagnose.py" --account "$EXPECTED_ACCOUNT" \
  --work-dir "$WORK_DIR" --s07-dir "$S07_DIR" l03
```

runnerはGatewayの`allowedClients`が元のS07 M2M Clientだけを許可することを読み戻し、対照Clientを同じScopeで作成します。対照Client IDのtokenはGatewayで拒否され、元Client IDのtokenは同じGateway toolで通ることを確認します。Client ID、Secret、token値は出力・保存しません。

対照ClientのIDだけが私有の`$WORK_DIR/s09-state.json`へ記録されます。対照Clientは第49〜53講の実習終了まで残し、[S10 L04の片付け手順](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/973ce37a0974b85c04300de4d7733979e1a4ad27/sections/s10/l04/README.md)で専用Poolと一緒に削除します。L03が完了したら再実行せず、[第51講の手順](../l04/README.md)へ進みます。
