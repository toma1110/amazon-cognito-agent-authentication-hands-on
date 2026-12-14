# L05: Runtime IDとARNを取り違えない

Runtimeの識別子は、AWSの操作ごとに必要な形式を確かめます。このケースでは、誤った形式をAWSへ送ることはしません。

## 実行

[共通手順](../README.md)で準備した専用環境をそのまま引き継ぎます。L05が未完了の場合に限り、次のコマンドを一度だけ実行します。`s09-state.json`にL05が完了済みと記録されている場合や、中断ロック・`started`状態が残る場合は再実行せず、共通READMEの確認手順に従います。

```bash
"$WORK_DIR/cli/bin/python" "$S09_DIR/diagnose.py" --account "$EXPECTED_ACCOUNT" \
  --work-dir "$WORK_DIR" --s07-dir "$S07_DIR" l05
```

runnerは、固定版のRuntime URL guardへARNをIDとして渡すとローカルで拒否されることを確認します。続けてAWSの`GetAgentRuntime`を正しいRuntime IDで読み、返されたARNが専用stateのARNと一致することを確認します。RuntimeのInvoke URLには、固定版と同じくARNをURL encodeして使います。

`GetAgentRuntime`にARNを渡した場合のサービス応答は試しません。この結果を他のAgentCore APIの引数形式へ一般化しません。L05が終わったら再実行せず、同じ環境のまま[第53講の手順](../l06/README.md)へ進みます。
