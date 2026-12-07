/** Only the first load may replace the project list with a full-page spinner. */
export function shouldShowProjectListLoading(loading: boolean, projectCount: number): boolean {
  return loading && projectCount === 0
}
