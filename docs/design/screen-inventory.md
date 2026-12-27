# Screen inventory

Initial screen list. IDs are planning references, not implementation identifiers. Platform scope follows [PRD section 14](../product/product-requirements.md#14-client-platform-scope-mvp): Android is the full client, Web a focused companion.

| ID | Screen | Primary purpose | Android | Web | Flow |
|---|---|---|:---:|:---:|---|
| P01 | Welcome / onboarding | Explain product and spaces | ✅ | ✅ | |
| P02 | Registration | Create account: enter an email address, open the emailed link, then choose a password (the link opens the Web page until App Links exist) | ✅ | ✅ | |
| P03 | Login / recovery | Access account | ✅ | ✅ | |
| P04 | Space selection | Choose active financial context | ✅ | ✅ | F1 |
| P05 | Home dashboard | Overview for the active personal space | ✅ | ✅ | F1 |
| P06 | Transaction list | Browse, search and filter activity | ✅ | Personal-space income and expense only | |
| P07 | Add transaction | Record income, expense, transfer, contribution or personally paid family expense | ✅ | Income and expense, personal space | F2, F3 |
| P08 | Transaction details | Review and edit a record | ✅ | Personal-space income and expense only | |
| P09 | Wallet overview | Browse wallets and balances | ✅ | ❌ (balances on the dashboard) | |
| P10 | Wallet details | Review wallet activity | ✅ | ❌ | |
| P11 | Create/edit wallet | Manage a wallet | ✅ | ❌ | |
| P12 | Budget overview | Monthly budget status | ✅ | ❌ (status on the dashboard) | |
| P13 | Set monthly budget | Set or edit the overall monthly limit | ✅ | ❌ | |
| P14 | Savings goals | Browse goal progress | ✅ | ❌ | |
| P15 | Create/edit goal | Set a target | ✅ | ❌ | |
| P16 | Insights dashboard | Review financial trends and summaries | ✅ | Spending summaries only | |
| P17 | Family overview | Shared balances, monthly totals, recent shared activity, members | ✅ | ✅ read-only | F5 |
| P18 | Family members | Manage membership and roles | ✅ | ❌ | |
| P19 | Invite members | Create and share an invitation link | ✅ | ❌ | F4 |
| P20 | Settings / account | Preferences (Android); sign out, data export, account deletion | ✅ | Minimal account page: sign out, export, deletion | |
| P21 | Accept invitation | Review and accept or decline an invitation | ✅ | ✅ minimal page | F4 |
| P22 | Activity history | Who changed shared records, and when | ✅ | ❌ | |

## Low-fidelity priority (M2)

The five core flows F1–F5 in the [user flows](user-flows.md), covering P04, P05, P07, P17, P19 and P21. Wireframes are greyscale and introduce no visual identity.

## High-fidelity design priority (M3)

Android first: home dashboard, add transaction, space switcher and family overview, transaction list, wallet overview. Then the Web companion screens. These screens establish the visual language from the existing Figma project and test important product decisions.

## Interaction and state coverage

For each screen, design the default, empty, loading, error, success, and permission-restricted states where relevant. Include small and larger Android layouts, and narrow and wide layouts for the Web companion screens.
