# L04: Discovery URLとHTTPSを送信前に検査する

誤ったDiscovery URLとHTTP schemeは、endpointへ問い合わせる前にローカルguardで拒否します。誤った接続先へHTTP要求を出さず、token、Secret、Authorization headerも送りません。

## 実行

[共通手順](../README.md)で準備した専用環境をそのまま引き継ぎます。L04が未完了の場合に限り、次のコマンドを一度だけ実行します。`s09-state.json`にL04が完了済みと記録されている場合や、中断ロック・`started`状態が残る場合は再実行せず、共通READMEの確認手順に従います。

```bash
"$WORK_DIR/cli/bin/python" "$S09_DIR/diagnose.py" --account "$EXPECTED_ACCOUNT" \
  --work-dir "$WORK_DIR" --s07-dir "$S07_DIR" l04
```

runnerは、専用PoolのIssuerと一致する既知のHTTPS Discovery endpointを1回読み、issuer・authorization endpoint・token endpoint・JWKS URIを照合します。その後、同じ入力guardへ誤ったDiscovery URLと`http://`のtoken endpointを渡し、ローカルで拒否されることを確認します。

この結果はローカルの入力検査を示します。CognitoやAgentCoreへ誤ったURLを送った、またはサービス側が拒否したという実測にはなりません。L04が終わったら再実行せず、同じ環境のまま[第52講の手順](../l05/README.md)へ進みます。
