import { CircleDot, ExternalLink, FolderGit2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { PublicLayout, Section } from '@/pages/public/PublicLayout'
import { REPO } from '@/pages/public/About'

export function Contact() {
  return (
    <PublicLayout eyebrow="Contact" title="Get in touch">
      <Section title="On GitHub">
        <div className="card flex max-w-3xl flex-wrap items-center gap-3">
          <Button asChild><a href={REPO} target="_blank" rel="noreferrer"><FolderGit2 /> Repository <ExternalLink /></a></Button>
          <Button asChild variant="outline"><a href={`${REPO}/issues/new`} target="_blank" rel="noreferrer"><CircleDot /> Open an issue <ExternalLink /></a></Button>
        </div>
      </Section>
    </PublicLayout>
  )
}
