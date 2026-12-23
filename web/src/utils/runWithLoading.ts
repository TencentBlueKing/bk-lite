/**
 * Run one request while a React loading flag is set. Apply the result in the
 * same turn as the await, before clearing the flag. Each request owns its
 * cleanup, including when another request is still pending.
 */
export async function runWithLoading<T>(
  setLoading: (loading: boolean) => void,
  request: () => Promise<T>,
  onSuccess?: (result: T) => void,
  onError?: (error: unknown) => void,
): Promise<void> {
  setLoading(true);
  try {
    const result = await request();
    onSuccess?.(result);
  } catch (error) {
    if (!onError) throw error;
    onError(error);
  } finally {
    setLoading(false);
  }
}
