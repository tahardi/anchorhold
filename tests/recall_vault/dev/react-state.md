# React State Notes

Keep state as close to where it is used as possible, and lift it up only when two siblings need it. Derive values during render instead of copying props into state; copied state goes stale.

`useEffect` is for syncing with something outside React, such as a subscription or the document title. Fetching data in an effect needs a cleanup flag so a slow response for an old query does not overwrite a newer one. A data-fetching library handles caching and races better.

For a form with many fields, one `useReducer` is easier to follow than ten `useState` calls.
