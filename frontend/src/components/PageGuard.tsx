import { Component, type ErrorInfo, type ReactNode } from 'react'
import { EmptyState, Icon } from './ui'

/** If a page crashes while drawing, show a message in its place and keep the menu working.
 *  Going to another `page` clears it. (React only offers this as a class.) */
export class PageGuard extends Component<{ page: string; children: ReactNode }, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  componentDidUpdate(before: { page: string }) {
    if (this.state.failed && before.page !== this.props.page) this.setState({ failed: false })
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Page crashed:', error, info.componentStack)
  }

  render() {
    if (!this.state.failed) return this.props.children
    return (
      <EmptyState icon={<Icon.alert />} title="This page ran into a problem">
        <p>The rest of the site still works.</p>
        <button type="button" className="mt-3 font-semibold underline" onClick={() => location.reload()}>Reload the page</button>
      </EmptyState>
    )
  }
}
