# Amazon Cognito 認証・認可ハンズオン

このリポジトリには、架空のFAQアプリを題材にした実習があります。講義順に進み、各実習のREADMEにある専用環境、確認、後片付けの手順に従ってください。AWSリソースを作る実習では、指定された学習用アカウントと東京リージョン `ap-northeast-1` を使います。実在の利用者やデータ、既存のPoolやGatewayは使いません。

## 開始前に用意するもの

- 指定された学習用AWSアカウントにログイン済みのAWS IAM Identity Centerセッション
- AWSマネジメントコンソールと、そこから開くCloudShell Bash
- AWS CLI v2。各READMEで追加のバージョン要件が指定されている場合はその条件に従います
- 第5章では、手元のWindows、macOSまたはLinux端末にPython 3.11以降とChrome。CloudShellだけで完結する手順ではありません
- 第6章では、Poolを作成する前に、CloudShellから固定版演習ファイルを取得し、README記載のチェックサムと照合すること

アクセスキーを作成したり、`aws configure` や `aws sso login` で別の認証情報を設定したりしません。作業前に、コンソールで指定の学習用アカウントと東京リージョンを選んだことを確かめ、CloudShellのSTSに表示されるアカウントが指定と一致するかを確認してください。アカウントが一致しない場合や、リージョンが `ap-northeast-1` でない場合は、実習コマンドを実行せずに停止してください。アカウント番号、ARN、パスワード、Client Secret、認可コード、トークンはREADME、端末履歴、共有記録へ貼り付けません。shell trace (`set -x`) を有効にしないでください。

## 講義順に実習する

各リンクは配布する固定コミットの教材です。第9章では、[共通手順](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/c4646aad0099d7656857e2eca9df7844f9a3f173/sections/s09/README.md)で専用環境と教材を一度だけ準備します。準備ができたら下の表から第49講を開き、第53講まで一つずつ進めてください。

| 順 | 講義 | 実習 | 固定版README |
| ---: | --- | --- | --- |
| 1 | S04 L04 | 専用User Poolと2種類のApp Clientを用意する | [S04 L04](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/2fa4c37fffa86e4be34169c084408cb745300fb9/sections/s04/l04/README.md) |
| 2 | S05 L05 | PKCEでローカルFAQ APIを呼ぶ | [S05 L05](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/7eccae46588072001758c427173a018bdd61ed3b/sections/s05/l05/README.md) |
| 3 | S06 L05 | M2M tokenで更新状況を読む | [S06 L05](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/800829c6cfea6ebcad4931c028c7b0ce2649d56e/sections/s06/l05/README.md) |
| 4 | S07 L03 | Runtime、Gateway、Lambdaの境界を確認する | [S07 L03](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/1e8ef2c00668e02b6b5f5f9bcf8bfc627b587642/sections/s07/l03/README.md) |
| 5 | S09 L02 | Secret欠落とScope不一致を切り分ける | [第49講の手順](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/c4646aad0099d7656857e2eca9df7844f9a3f173/sections/s09/l02/README.md) |
| 6 | S09 L03 | allowedClients不一致を切り分ける | [第50講の手順](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/c4646aad0099d7656857e2eca9df7844f9a3f173/sections/s09/l03/README.md) |
| 7 | S09 L04 | Discovery URLとHTTPS schemeを確認する | [第51講の手順](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/c4646aad0099d7656857e2eca9df7844f9a3f173/sections/s09/l04/README.md) |
| 8 | S09 L05 | Runtime IDとARNを区別する | [第52講の手順](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/c4646aad0099d7656857e2eca9df7844f9a3f173/sections/s09/l05/README.md) |
| 9 | S09 L06 | トークン期限とIAM権限不足を区別する | [第53講の手順](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/c4646aad0099d7656857e2eca9df7844f9a3f173/sections/s09/l06/README.md) |
| 10 | S10 L04 | 検証環境を依存関係順に片付ける | [S10 L04](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/c4646aad0099d7656857e2eca9df7844f9a3f173/sections/s10/l04/README.md) |

## 準備・再開・片付けの補足

実習一覧の固定版READMEに加え、各講義で必要な準備や再開手順は次の固定版補足を参照してください。

- 第26講｜PCに演習ファイルを用意 [固定版ZIPの取得・展開](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/2b8c0645f6abf31839763e926adbac0f9f2c3449/sections/s05/l05/README.md#L146-L164)
- 第26講｜演習用パスワードと初回サインイン [パスワード準備の手順](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/c4fcf486f62abd2a52907e7ed7dc414e894a539d/sections/s05/l05/README.md#L135-L139)
- 第33講｜CloudShellから固定版ファイルを取得・照合 [取得手順](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/26545fa14ef462455b55fc7d7aa4a3f71e022114/sections/s06/l05/README.md#L48-L87)
- 第9章｜教材の取得・展開をやり直す [第7章の作業ディレクトリと状態ファイルを引き継いで再開](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/c4646aad0099d7656857e2eca9df7844f9a3f173/sections/s09/README.md#L28-L75)
- 第59講｜AWS側の完了記録から片付けを再開 [片付けの確認手順](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/c4646aad0099d7656857e2eca9df7844f9a3f173/sections/s10/l04/README.md#L7-L13)

## 環境を分けて引き継ぐ

S04 L04、S05 L05、S06 L05は、それぞれ専用のPool、状態ファイル、後片付け手順を持つ別の実習です。前の実習のPoolを次の実習へ流用せず、各READMEで作成した対象だけを照合して削除します。S05ではローカル端末でPythonの読み取り専用APIを起動し、Chromeから `localhost` で確認します。サーバーをLANへ公開したり、ポート転送したりしません。

S07 L03は、専用環境を作成し、許可・拒否の比較を行い、その環境を片付ける一続きの実習です。最初の一度はREADMEどおり `provision`、`test`、`cleanup` まで完了します。ここを終えた後、S09 L02–L06を始めるには、**S07 L03の固定版を使って別の新しい専用環境を準備・作成します**。2回目はREADMEの教材取得と準備、`provision` までを行い、S07の `test` と `cleanup` は実行しません。作成した同じ環境、作業ディレクトリ、状態ファイルをS09の5ケースへ引き継ぎます。S09のケースは順に1つずつ実行し、完了したケースを再実行しません。

S10 L04は、この**S09で使った同じ専用環境と状態ファイル**を片付ける手順です。S09が終わったら新しい要求を送らず、まず手順1で記録を確認します。初めて片付ける場合は、元の作業場所を確認して手順2を実行します。同じ実行で終了コードが0、`DEDICATED_AWS_CLEANUP_FINISHED=true` が表示され、停止表示がなければAWS側は完了です。手順3に従い、専用リソースの確認結果と管理シークレットの状態を記録してください。完了済みで作業フォルダーだけが残っている場合は、AWS側の操作を繰り返さず手順4へ進みます。ログやAPIへのアクセス拒否はリソース不在の証明になりません。状態ファイルを失った、対象が一致しない、処理が途中で止まった場合は、作り直したり削除を推測したりせず、そのREADMEの停止・確認手順に従ってください。

## 費用とデータの扱い

AWS利用料が発生することがあります。料金と見積りは各固定版READMEの記載と公式料金ページを確認してください。金額は実行量、アカウント条件、料金改定で変わり、事前見積りは請求額の保証ではありません。想定外の再試行を行う前に、作成済みリソースと追加費用を確認します。請求額をBillingで確認していない場合は「未確認」と扱ってください。

教材は架空の利用者とFAQデータを使います。秘密情報やトークンをファイルや共有記録に残さず、各実習が指定する専用リソースだけを操作してください。講義別READMEの手順が実行可能であることと、この案内が全実習を通して確認済みであることは別です。このルートREADMEは入口と環境の引き継ぎを案内するもので、通し実行済みの証明ではありません。
