import { App, Tags } from 'aws-cdk-lib'
import { InvestingAgentStack } from '../lib/stack'

const app = new App()

// Required by the account's FinOps tag rule (FinOpsAccelerator-required-tags).
Tags.of(app).add('CostCentre', 'personal')
Tags.of(app).add('Environment', 'prod')
Tags.of(app).add('Team', 'o.demir')
Tags.of(app).add('Project', 'investing-agent')

new InvestingAgentStack(app, 'InvestingAgent', {
  env: { account: '891377052501', region: 'eu-central-1' },
  alertEmail: 'demironur004@gmail.com',
  // Monthly cost alarms: about 0.5% and 1% of the portfolio per year (concept §7), in USD.
  budgetsUsd: [32, 65],
  // Monthly alarm for the AI analyst alone (Claude on Amazon Bedrock).
  bedrockBudgetUsd: 30,
})
