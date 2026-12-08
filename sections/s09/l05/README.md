# L05: Runtime IDとARNを取り違えない

Runtimeの識別子は、AWSの操作ごとに必要な形式を確かめます。このケースでは、誤った形式をAWSへ送ることはしません。

## 実行

共通の[`sections/s09/README.md`](../README.md)でS07 fixtureとAWS readbackを確認してから、次のコマンドを1回だけ実行します。

```bash
"$WORK_DIR/cli/bin/python" "$S09_DIR/diagnose.py" --account "$EXPECTED_ACCOUNT" \
  --work-dir "$WORK_DIR" --s07-dir "$S07_DIR" l05
```

runnerは、固定版のRuntime URL guardへARNをIDとして渡すとローカルで拒否されることを確認します。続けてAWSの`GetAgentRuntime`を正しいRuntime IDで読み、返されたARNが専用stateのARNと一致することを確認します。RuntimeのInvoke URLには、固定版と同じくARNをURL encodeして使います。

`GetAgentRuntime`にARNを渡した場合のサービス応答は試しません。この結果を他のAgentCore APIの引数形式へ一般化しません。
