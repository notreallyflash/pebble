# User flows

## Add transaction

```mermaid
flowchart TD
  A[Open active space dashboard] --> B[Tap Add transaction]
  B --> C{Transaction type}
  C -->|Income| D[Enter amount and category]
  C -->|Expense| E[Enter amount and category]
  C -->|Transfer| F[Choose source and destination wallets]
  D --> G[Choose wallet, date and note]
  E --> G
  F --> H[Validate transfer]
  G --> I[Review and save]
  H --> I
  I --> J{Save successful?}
  J -->|Yes| K[Update balance and summaries]
  J -->|No| L[Show actionable error]
```

## Switch space

```mermaid
flowchart TD
  A[Open space switcher] --> B[List accessible spaces]
  B --> C[Select personal or family space]
  C --> D[Load selected space context]
  D --> E[Update dashboard and data]
```

## Create family space

```mermaid
flowchart TD
  A[Start create family space] --> B[Enter name and primary currency]
  B --> C[Create space]
  C --> D[Creator becomes owner]
  D --> E[Invite member]
  E --> F[Member accepts invitation]
  F --> G[Activate membership and role]
```

## Create savings goal

```mermaid
flowchart TD
  A[Open Savings goals] --> B[Create goal]
  B --> C[Enter name, target and optional date]
  C --> D[Save goal]
  D --> E[Record contributions over time]
  E --> F[Update goal progress]
```

## Flow design requirements

- Keep the active space visible throughout financial entry.
- Use type-specific forms for income, expense, and transfer.
- Do not request a category for a transfer.
- Explain validation errors at the point of action.
- Confirm destructive actions and make recovery behaviour explicit.
