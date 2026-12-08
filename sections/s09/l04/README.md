# L04: Discovery URLとHTTPSを送信前に検査する

誤ったDiscovery URLとHTTP schemeは、endpointへ問い合わせる前にローカルguardで拒否します。誤った接続先へHTTP要求を出さず、token、Secret、Authorization headerも送りません。

## 実行

共通の[`sections/s09/README.md`](../README.md)でS07 fixtureとAWS readbackを確認してから、次のコマンドを1回だけ実行します。

```bash
"$WORK_DIR/cli/bin/python" "$S09_DIR/diagnose.py" --account "$EXPECTED_ACCOUNT" \
  --work-dir "$WORK_DIR" --s07-dir "$S07_DIR" l04
```

runnerは、専用PoolのIssuerと一致する既知のHTTPS Discovery endpointを1回読み、issuer・authorization endpoint・token endpoint・JWKS URIを照合します。その後、同じ入力guardへ誤ったDiscovery URLと`http://`のtoken endpointを渡し、ローカルで拒否されることを確認します。

この結果はローカルの入力検査を示します。CognitoやAgentCoreへ誤ったURLを送った、またはサービス側が拒否したという実測にはなりません。
