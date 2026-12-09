# 検証用環境を安全に片付ける

この手順は、第7章第3講の固定版が作成した専用環境を、依存関係を確認しながら片付けるためのものです。新しい環境は作りません。過去の検証結果は手順の根拠であり、あなたのAWS環境が削除済みである証明にはなりません。

対象は、同じAWSアカウントの東京リージョン（ap-northeast-1）で、第7章の固定版を使って自分が作成した専用の1組だけです。第4〜6章の実習は別の作業フォルダーと手順を使うため、ここでは削除しません。

## 1. 作業を止め、記録を確認する

対象はあなた自身が作成した同じ専用環境に限り、完了記録は同じ実行の固定版出力 `DEDICATED_AWS_CLEANUP_FINISHED=true` と終了コード `0` の両方です。

- **完了記録がそろっている場合** 秘密情報を含まない記録を保存します。第1節の残りと第2・3節のAWS向け手順は実行しません。同じCloudShellで元の `WORK_DIR` が残ると確認できた場合は[4. 作業フォルダーを片付ける](#4-作業フォルダーを片付ける)へ進みます。すでに削除済みと確認できた場合はその結果を記録して終了します。元のフォルダーを特定できない場合は削除せず、記録を保持して作業を止め、担当者へ相談してください。
- **完了記録がそろわない場合** 同じ専用 `WORK_DIR` と状態ファイルが残り、その同一性と所有を確認できる場合に限り、以下の既存確認を続けます。確認できない場合は記録と状態を保持して作業を止め、担当者へ相談してください。AWS環境を作り直しません。

1. 新しいテスト要求やトークン要求を送りません。実行中のクライアントやプロセスを止め、CloudShellの既存端末を使います。
2. AWSコンソールで選んだ学習アカウントとリージョンが、実習時と同じであることを確認します。
3. 第7章のREADMEで作った同じCloudShellセッションの変数 WORK_DIR、SOURCE_DIR、EXPECTED_ACCOUNT を使います。S07では、SOURCE_DIRに固定コミット 947cbc7ffed6cdd91a3a519fc7db5b33443b12b5 の sections/s07/l03 を展開し、WORK_DIRに専用の state.json と outcomes.json を保存しています。

```bash
if [[ -n "$WORK_DIR" && -n "$SOURCE_DIR" && "$EXPECTED_ACCOUNT" =~ ^[0-9]{12}$ && -x "$WORK_DIR/cli/bin/python" && -f "$SOURCE_DIR/integrated_runner.py" && -f "$WORK_DIR/state.json" ]]; then
  printf 'S07作業状態を確認しました。\n'
else
  printf '必要な変数・固定ソース・実行環境・専用stateがありません。ここで停止してください。\n' >&2
fi
```

どれかが失敗した場合は先へ進みません。別の端末や別の作業フォルダーから値を流用したり、AWSリソース名から作業状態を推測したりしないでください。作業フォルダーや状態ファイルを先に削除しないでください。

## 2. 固定版のcleanupを実行する

第7章の固定版は、保存された専用状態のアカウント、リージョン、所有タグ、名前、ARNを照合してから削除します。照合できない対象や読み取りエラーがあれば停止し、状態ファイルを保持します。AWSのアクセス拒否や通信エラーは「存在しない」結果ではありません。

作業を止めたまま、同じ端末で次を実行します。

```bash
if cleanup_output=$("$WORK_DIR/cli/bin/python" "$SOURCE_DIR/integrated_runner.py" --account "$EXPECTED_ACCOUNT" --work-dir "$WORK_DIR" cleanup 2>&1); then
  cleanup_status=0
else
  cleanup_status=$?
fi
printf '%s\n' "$cleanup_output"
if [[ $cleanup_status -eq 0 ]] && grep -Fxq -- 'DEDICATED_AWS_CLEANUP_FINISHED=true' <<< "$cleanup_output"; then
  printf 'cleanup終了コード0、完了マーカーあり。\n'
else
  printf 'cleanup未完了です。WORK_DIRとstate.jsonを保ち、ここで停止してください。\n' >&2
fi
```

この固定版は依存関係に沿って、Runtimeと既定の DEFAULT エンドポイントを削除して完了を待ち、Runtimeの管理ワークロードID、専用ログ、実行ロール、コード用S3を確認・片付けます。その後、Harness、Gateway target、Gateway、OAuth資格情報プロバイダーとその管理シークレット、Lambdaと専用ログ、専用ロール、CognitoドメインとPoolを処理し、Gatewayの管理ワークロードIDを読み戻します。既定の DEFAULT はRuntime本体に属し、別に削除しません。

資格情報プロバイダーと管理シークレットは固定版が扱います。シークレットの値を表示、コピー、手動削除しないでください。固定版が読み戻した時点ですでに不在なら不在、削除予約済みならその状態を記録します。存在する場合だけ、ARNと所有タグを照合して7日間の復旧期間を指定した削除を予約します。削除予約は完全消去ではないため、他の対象の削除完了とは区別して記録します。

## 3. 完了結果を読み、記録する

次の両方が成立したときだけ、この実行を完了として記録します。

- 終了コードが 0
- 出力に DEDICATED_AWS_CLEANUP_FINISHED=true がある

出力に RUNTIME_CLEANUP_STOPPED、CONNECTED_RESOURCE_CLEANUP_STOPPED、INTEGRATED_EXERCISE_STOPPED がある、終了コードが0以外、または完了マーカーがない場合は完了扱いにしません。CloudShellを閉じず、WORK_DIRと状態ファイルを保ち、最初の停止理由と確認できた範囲を記録します。再実行の前に、同じ専用状態とリソースの現在状態を確認してください。リソースの不在を推測して先へ進まないでください。

完了時は、実リソースIDやARNを公開せず、次を記録します。

- 実行日、リージョン、使用したS07固定版コミット
- cleanupの終了コード、完了マーカーの有無
- Runtime、DEFAULT、Harness、Gatewayとtarget、Lambda、S3、IAMロール、CognitoドメインとPool、管理ワークロードID、およびRuntime・Lambdaログについて、固定版の確認が完了したか
- 管理シークレットが不在、削除予約済み、または今回削除予約されたか、その読み戻し結果
- 作業フォルダーを削除したか、AWS請求額を実際に確認したか

固定版は所有するリソースと専用ログを照合して削除します。予期しないロググループやアクセス拒否があれば、削除済みとは記録しません。S07の検証記録では、専用RuntimeとLambdaのロググループはいずれも0件でした。これはその検証時点の観測であり、あなたの環境での結果ではありません。

## 4. 作業フォルダーを片付ける

削除完了を確認し、必要な秘匿情報を含まない記録を保存してから、第7章READMEに載っている専用フォルダー確認コマンドを実行します。その確認は今回の /tmp/u5-cog-s07-l03-i601-… フォルダーだけを対象にします。フォルダーの所有者、場所、名前、権限がコマンドの条件と一致しない場合は削除せず停止します。作業フォルダーが削除できたことを確認してから、使用したCloudShell端末を閉じます。

state.json、トークン、Secret、アカウント番号、リソースID、ARN、未加工ログは教材や共有記録に貼り付けません。AWSリソースの不在確認と、AWS Billing and Cost Managementでの請求確認は別です。請求額を調べていない場合は「未確認」と記録してください。過去のS09実行でも実請求額は確認していません。利用料金やログ保存料金は実行量・アカウント条件によって変わります。 [Amazon Cognito料金](https://aws.amazon.com/cognito/pricing/) · [Amazon Bedrock AgentCore料金](https://aws.amazon.com/bedrock/agentcore/pricing/)

## 参照する固定教材と証跡

- [第7章第3講 固定版 README（コミット 947cbc7）](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/947cbc7ffed6cdd91a3a519fc7db5b33443b12b5/sections/s07/l03/README.md)
- [第9章 固定版 README（コミット 693ea97）](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/693ea97e3cda89501b6a2fdcd869ddd75bd8b876/sections/s09/README.md)

第9章の記録では、専用環境のcleanup後に別のAWS API読み戻しを行い、専用RuntimeとDEFAULT、Gatewayとtarget、資格情報プロバイダー、Lambda、IAMロール、S3、Cognito Poolとドメイン、App Client、管理ワークロードIDを確認しました。Runtime・Lambdaロググループは各0件で、一時作業領域も削除済みでした。これは2026年12月8日の特定の専用環境での結果です。第9章の同じ実行ではGateway要求9回、Cognito M2Mトークン要求7回でした。これらは履歴上の実測数であり、次の実行の上限や料金ではありません。AWSの実請求額は未確認です。
