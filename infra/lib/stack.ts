import * as path from 'path'
import { CfnOutput, Duration, RemovalPolicy, Stack, StackProps, TimeZone } from 'aws-cdk-lib'
import { Construct } from 'constructs'
import * as apigw from 'aws-cdk-lib/aws-apigatewayv2'
import { HttpUserPoolAuthorizer } from 'aws-cdk-lib/aws-apigatewayv2-authorizers'
import { HttpLambdaIntegration } from 'aws-cdk-lib/aws-apigatewayv2-integrations'
import * as budgets from 'aws-cdk-lib/aws-budgets'
import * as cloudfront from 'aws-cdk-lib/aws-cloudfront'
import * as origins from 'aws-cdk-lib/aws-cloudfront-origins'
import * as cognito from 'aws-cdk-lib/aws-cognito'
import * as ec2 from 'aws-cdk-lib/aws-ec2'
import * as iam from 'aws-cdk-lib/aws-iam'
import * as lambda from 'aws-cdk-lib/aws-lambda'
import * as logs from 'aws-cdk-lib/aws-logs'
import * as rds from 'aws-cdk-lib/aws-rds'
import * as s3 from 'aws-cdk-lib/aws-s3'
import * as s3deploy from 'aws-cdk-lib/aws-s3-deployment'
import * as scheduler from 'aws-cdk-lib/aws-scheduler'
import * as targets from 'aws-cdk-lib/aws-scheduler-targets'

export interface InvestingAgentProps extends StackProps {
  alertEmail: string
  budgetsUsd: number[]
}

/**
 * The whole app in one stack (docs: .scratch/investing-agent-v1/deploy-plan.md).
 * No NAT gateway: Lambdas run outside the VPC and reach Aurora through the RDS Data API.
 */
export class InvestingAgentStack extends Stack {
  constructor(scope: Construct, id: string, props: InvestingAgentProps) {
    super(scope, id, props)
    const root = path.join(__dirname, '..', '..')

    // Database: Aurora Serverless v2 that pauses to zero, reachable only via the Data API.
    const vpc = new ec2.Vpc(this, 'Vpc', {
      maxAzs: 2,
      natGateways: 0,
      subnetConfiguration: [{ name: 'db', subnetType: ec2.SubnetType.PRIVATE_ISOLATED }],
    })
    const database = new rds.DatabaseCluster(this, 'Database', {
      engine: rds.DatabaseClusterEngine.auroraPostgres({ version: rds.AuroraPostgresEngineVersion.VER_16_9 }),
      writer: rds.ClusterInstance.serverlessV2('writer'),
      serverlessV2MinCapacity: 0,
      serverlessV2MaxCapacity: 2,
      serverlessV2AutoPauseDuration: Duration.minutes(10),
      enableDataApi: true,
      vpc,
      vpcSubnets: { subnetType: ec2.SubnetType.PRIVATE_ISOLATED },
      defaultDatabaseName: 'investing',
      credentials: rds.Credentials.fromGeneratedSecret('investing'),
      storageEncrypted: true,
      backup: { retention: Duration.days(7) },
      removalPolicy: RemovalPolicy.SNAPSHOT,
    })

    // Backend: one package, two entry points (built by build-lambda.sh).
    const code = lambda.Code.fromAsset(path.join(root, 'infra', 'build', 'lambda'))
    const environment = {
      AURORA_CLUSTER_ARN: database.clusterArn,
      AURORA_SECRET_ARN: database.secret!.secretArn,
      AURORA_DATABASE: 'investing',
      HOME: '/tmp', // yfinance writes a small cache under $HOME
    }
    const backend = (name: string, handler: string, timeout: Duration, extra: Record<string, string> = {}) => {
      const fn = new lambda.Function(this, name, {
        runtime: lambda.Runtime.PYTHON_3_12,
        architecture: lambda.Architecture.ARM_64,
        code,
        handler,
        memorySize: 1024,
        timeout,
        environment: { ...environment, ...extra },
        logGroup: new logs.LogGroup(this, `${name}Logs`, {
          retention: logs.RetentionDays.ONE_MONTH,
          removalPolicy: RemovalPolicy.DESTROY,
        }),
      })
      database.grantDataApiAccess(fn)
      return fn
    }
    // The live check's snapshot and alert state: read every 5 minutes in market hours, so
    // the live check never has to wake the database.
    const snapshots = new s3.Bucket(this, 'Snapshots', {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      enforceSSL: true,
      encryption: s3.BucketEncryption.S3_MANAGED,
      removalPolicy: RemovalPolicy.DESTROY,
      autoDeleteObjects: true,
    })
    // The FRED API key (US data release dates) is an SSM SecureString created by hand, so the
    // key never passes through the stack. AWS's own key (aws/ssm) decrypts it.
    const fredKeyParameter = '/investing-agent/fred-api-key'
    // Claude on Bedrock writes one line on the likely reason for a theme shock, and reads
    // the storylines' headlines (summaries and proposals). Haiku 4.5
    // through the EU cross-region inference profile; paid from this account's AWS credits.
    const bedrockModel = 'eu.anthropic.claude-haiku-4-5-20251001-v1:0'
    const jobs = backend('Jobs', 'investing_agent.aws.jobs', Duration.minutes(15), {
      ALERT_EMAIL_FROM: props.alertEmail,
      ALERT_EMAIL_TO: props.alertEmail,
      SEC_CONTACT_EMAIL: props.alertEmail, // SEC EDGAR asks for a contact in the User-Agent
      SNAPSHOT_BUCKET: snapshots.bucketName,
      FRED_API_KEY_PARAMETER: fredKeyParameter,
      BEDROCK_MODEL: bedrockModel,
    })
    // The API starts the jobs in the background after an upload, so new stocks get prices,
    // and rewrites the snapshot when an input changes.
    const api = backend('Api', 'investing_agent.aws.api', Duration.seconds(29), {
      JOBS_FUNCTION_NAME: jobs.functionName,
      SNAPSHOT_BUCKET: snapshots.bucketName,
    })
    jobs.grantInvoke(api)
    jobs.addToRolePolicy(new iam.PolicyStatement({
      actions: ['ssm:GetParameter'],
      resources: [`arn:aws:ssm:${this.region}:${this.account}:parameter${fredKeyParameter}`],
    }))
    jobs.addToRolePolicy(new iam.PolicyStatement({
      actions: ['bedrock:InvokeModel'],
      resources: [
        `arn:aws:bedrock:${this.region}:${this.account}:inference-profile/${bedrockModel}`,
        // the EU profile routes to the model in any EU region
        'arn:aws:bedrock:*::foundation-model/anthropic.claude-haiku-4-5-20251001-v1:0',
      ],
    }))
    snapshots.grantReadWrite(jobs)
    snapshots.grantReadWrite(api)

    // Email: the SES identity already exists and is verified in this account (created outside
    // this stack), so it is referenced, not created.
    jobs.addToRolePolicy(new iam.PolicyStatement({
      actions: ['ses:SendEmail'],
      resources: [`arn:aws:ses:${this.region}:${this.account}:identity/${props.alertEmail}`],
    }))

    // Schedules, Berlin time, trading days.
    const run = (id: string, cron: scheduler.CronOptionsWithTimezone, jobNames: string[]) =>
      new scheduler.Schedule(this, id, {
        schedule: scheduler.ScheduleExpression.cron(cron),
        target: new targets.LambdaInvoke(jobs, { input: scheduler.ScheduleTargetInput.fromObject({ jobs: jobNames }) }),
      })
    const berlin = { timeZone: TimeZone.EUROPE_BERLIN }
    // Live rule check every 5 minutes from the Xetra open (09:00) to the US close (22:00).
    // It reads the snapshot from S3 and quotes from Yahoo; the database stays paused.
    run('LiveCheck', { ...berlin, minute: '*/5', hour: '9-21', weekDay: 'MON-FRI' }, ['live-check'])
    // After the US close: closing prices, new holdings matched to tickers, all 12 rules, what
    // changed, tomorrow's snapshot; then dividend dates for the calendar (last: a Yahoo failure
    // there must not hold up the rule check), and an email about new opportunities.
    run('EveningRun', { ...berlin, minute: '30', hour: '22', weekDay: 'MON-FRI' }, ['refresh-market', 'match-tickers', 'evening-check', 'refresh-calendar', 'opportunities'])
    // Every evening at 19:00, weekends too (Monday's reports are announced on Sunday): fresh
    // Fed, ECB and US data release dates, then one briefing email about tomorrow: held stocks
    // that report, and market events with what is at stake for your themes.
    run('Briefing', { ...berlin, minute: '0', hour: '19' }, ['refresh-macro', 'shocks', 'storylines', 'briefing'])
    // Scores: the tradable list on a weekday evening (gettex keeps its files for a day, so
    // none exist at weekends), Saturday-night batches of 13 minutes that classify, check market
    // caps and score the whole universe, then fresh fundamentals for holdings and watchlist,
    // and the weekly role update (a new role takes over after 4 weeks in a row).
    run('UniverseList', { ...berlin, minute: '30', hour: '21', weekDay: 'TUE' }, ['universe-list'])
    run('UniverseBatches', { ...berlin, minute: '*/15', hour: '0-6', weekDay: 'SAT' }, ['universe'])
    run('WeeklyScores', { ...berlin, minute: '0', hour: '8', weekDay: 'SAT' }, ['refresh-fundamentals', 'update-roles'])

    // Web hosting: private bucket behind CloudFront; /api/* goes to the HTTP API.
    const site = new s3.Bucket(this, 'Site', {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      enforceSSL: true,
      encryption: s3.BucketEncryption.S3_MANAGED,
      removalPolicy: RemovalPolicy.RETAIN,
    })

    // Sign-in: one user, created by hand, MFA with an authenticator app.
    const users = new cognito.UserPool(this, 'Users', {
      selfSignUpEnabled: false,
      signInAliases: { email: true },
      mfa: cognito.Mfa.REQUIRED,
      mfaSecondFactor: { otp: true, sms: false },
      passwordPolicy: { minLength: 14, requireSymbols: false },
      accountRecovery: cognito.AccountRecovery.EMAIL_ONLY,
      removalPolicy: RemovalPolicy.RETAIN,
    })
    const domain = users.addDomain('Domain', {
      cognitoDomain: { domainPrefix: `investing-agent-${this.account}` },
    })

    const httpApi = new apigw.HttpApi(this, 'HttpApi')
    const distribution = new cloudfront.Distribution(this, 'Web', {
      defaultBehavior: {
        origin: origins.S3BucketOrigin.withOriginAccessControl(site),
        viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
      },
      additionalBehaviors: {
        '/api/*': {
          origin: new origins.HttpOrigin(`${httpApi.apiId}.execute-api.${this.region}.amazonaws.com`),
          viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.HTTPS_ONLY,
          allowedMethods: cloudfront.AllowedMethods.ALLOW_ALL,
          cachePolicy: cloudfront.CachePolicy.CACHING_DISABLED,
          originRequestPolicy: cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
        },
      },
      defaultRootObject: 'index.html',
      errorResponses: [403, 404].map((httpStatus) => ({
        httpStatus, responseHttpStatus: 200, responsePagePath: '/index.html', ttl: Duration.minutes(5),
      })),
    })
    const appUrl = `https://${distribution.distributionDomainName}/`
    // Emails end with a link straight to the screen they are about.
    jobs.addEnvironment('APP_URL', appUrl)

    const client = users.addClient('Web', {
      generateSecret: false,
      authFlows: {},
      oAuth: {
        flows: { authorizationCodeGrant: true },
        scopes: [cognito.OAuthScope.OPENID, cognito.OAuthScope.EMAIL],
        callbackUrls: [appUrl],
        logoutUrls: [appUrl],
      },
      idTokenValidity: Duration.hours(1),
      refreshTokenValidity: Duration.days(30),
    })

    httpApi.addRoutes({
      path: '/api/{proxy+}',
      methods: [apigw.HttpMethod.ANY],
      integration: new HttpLambdaIntegration('ApiIntegration', api),
      authorizer: new HttpUserPoolAuthorizer('Users', users, { userPoolClients: [client] }),
    })

    new s3deploy.BucketDeployment(this, 'WebFiles', {
      destinationBucket: site,
      distribution,
      sources: [
        s3deploy.Source.asset(path.join(root, 'frontend', 'dist')),
        s3deploy.Source.jsonData('config.json', {
          domain: `https://${domain.domainName}.auth.${this.region}.amazoncognito.com`,
          clientId: client.userPoolClientId,
          redirectUri: appUrl,
        }),
      ],
    })

    for (const limit of props.budgetsUsd) {
      new budgets.CfnBudget(this, `Budget${limit}`, {
        budget: {
          budgetName: `investing-agent-${limit}usd`,
          budgetType: 'COST',
          timeUnit: 'MONTHLY',
          budgetLimit: { amount: limit, unit: 'USD' },
          // Whole-account spend: this is an organization member account, and only the
          // management account can activate tags for cost filters.
        },
        notificationsWithSubscribers: [{
          notification: { notificationType: 'ACTUAL', comparisonOperator: 'GREATER_THAN', threshold: 100 },
          subscribers: [{ subscriptionType: 'EMAIL', address: props.alertEmail }],
        }],
      })
    }

    new CfnOutput(this, 'Url', { value: appUrl })
    new CfnOutput(this, 'UserPoolId', { value: users.userPoolId })
  }
}
