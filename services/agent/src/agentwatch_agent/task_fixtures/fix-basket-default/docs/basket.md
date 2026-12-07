# Shopping basket

## Adding items

`add_item` adds an item to a basket and returns that basket. Called without a basket, it
starts a new empty basket on every call, so items from an earlier call never appear. A basket
the caller passes, even an empty one, is changed in place and returned, never copied or
replaced.

## Order

Items stay in the order they were added.
