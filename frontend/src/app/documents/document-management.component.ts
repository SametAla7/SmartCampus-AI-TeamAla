import { CommonModule } from '@angular/common';
import { Component, OnDestroy, OnInit, inject } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { HttpErrorResponse } from '@angular/common/http';
import { Router } from '@angular/router';
import { Subscription, interval, startWith, switchMap } from 'rxjs';
import { AuthService } from '../services/auth.service';
import { DocumentAuditEvent, DocumentManagementService, DocumentSyncJob, DocumentVersion, Formation, KnowledgeDocument } from '../services/document-management.service';

type PublicationFilter = 'ALL' | 'BROUILLON' | 'PUBLIE' | 'RETIRE';

@Component({
  selector: 'app-document-management',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './document-management.component.html',
  styleUrls: ['./document-management.component.css']
})
export class DocumentManagementComponent implements OnInit, OnDestroy {
  private api = inject(DocumentManagementService);
  private auth = inject(AuthService);
  private router = inject(Router);
  private refreshSubscription?: Subscription;

  documents: KnowledgeDocument[] = [];
  formations: Formation[] = [];
  jobs: DocumentSyncJob[] = [];
  selected: KnowledgeDocument | null = null;
  versions: DocumentVersion[] = [];
  auditEvents: DocumentAuditEvent[] = [];
  loading = true;
  saving = false;
  error = '';
  success = '';
  search = '';
  filter: PublicationFilter = 'ALL';
  showForm = false;
  form = this.emptyForm();
  selectedFile: File | null = null;
  versionFile: File | null = null;
  uploadingVersion = false;
  publishingVersion: number | null = null;
  retiring = false;
  retryingJob: string | null = null;
  role = '';
  userName = '';

  get filteredDocuments(): KnowledgeDocument[] {
    const term = this.search.trim().toLocaleLowerCase();
    return this.documents.filter(doc =>
      (this.filter === 'ALL' || doc.statut_publication === this.filter) &&
      (!term || `${doc.titre} ${doc.categorie} ${doc.institution} ${doc.nom}`.toLocaleLowerCase().includes(term))
    );
  }

  ngOnInit(): void {
    const user = this.auth.getUser();
    if (!user || !['RESPONSABLE', 'ADMINISTRATEUR'].includes(user.role)) {
      this.router.navigate([user ? this.auth.homeRoute(user.role) : '/login']);
      return;
    }
    this.role = user.role;
    this.userName = user.nom;
    this.loadDocuments();
    this.api.formations().subscribe({ next: result => this.formations = result.items ?? [] });
    this.refreshSubscription = interval(5000).pipe(startWith(0), switchMap(() => this.api.jobs())).subscribe({
      next: jobs => {
        this.jobs = jobs;
        if (jobs.some(job => job.statut === 'PENDING' || job.statut === 'RUNNING')) {
          this.loadDocuments(false);
          if (this.selected) this.loadDetails(this.selected.id);
        }
      },
      error: err => this.error = this.messageFor(err, 'Impossible de charger les traitements documentaires.')
    });
  }

  ngOnDestroy(): void { this.refreshSubscription?.unsubscribe(); }

  openCreate(): void {
    this.selected = null; this.form = this.emptyForm(); this.selectedFile = null;
    this.showForm = true; this.error = ''; this.success = '';
  }

  edit(doc: KnowledgeDocument): void {
    this.selected = doc;
    this.form = { titre: doc.titre, categorie: doc.categorie, institution: doc.institution, parcours_id: doc.parcours_id ?? '' };
    this.selectedFile = null; this.showForm = true; this.error = ''; this.success = '';
  }

  closeForm(): void { this.showForm = false; this.selectedFile = null; }

  chooseFile(event: Event, target: 'new' | 'version'): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0] ?? null;
    if (file && !/\.(pdf|docx)$/i.test(file.name)) {
      this.error = 'Choisissez un fichier PDF ou DOCX.';
      input.value = '';
      return;
    }
    if (target === 'new') this.selectedFile = file; else this.versionFile = file;
    this.error = '';
  }

  save(): void {
    if (this.saving) return;
    this.error = ''; this.success = '';
    if (!this.form.titre.trim() || !this.form.categorie.trim()) { this.error = 'Le titre et la catégorie sont obligatoires.'; return; }
    if (!this.selected && !this.selectedFile) { this.error = 'Sélectionnez un fichier PDF ou DOCX.'; return; }
    this.saving = true;
    const request = this.selected
      ? this.api.update(this.selected.id, { ...this.form, titre: this.form.titre.trim(), categorie: this.form.categorie.trim(), parcours_id: this.form.parcours_id || null })
      : this.api.create({ ...this.form, titre: this.form.titre.trim(), categorie: this.form.categorie.trim(), parcours_id: this.form.parcours_id || null, file: this.selectedFile! });
    request.subscribe({
      next: doc => {
        this.saving = false; this.closeForm(); this.success = this.selected ? 'Informations enregistrées.' : 'Document ajouté. Extraction et indexation en cours.';
        this.selected = doc; this.loadDocuments(); this.loadDetails(doc.id);
      },
      error: err => { this.saving = false; this.error = this.messageFor(err, 'Le document n’a pas pu être enregistré.'); }
    });
  }

  select(doc: KnowledgeDocument): void {
    this.selected = doc; this.error = ''; this.loadDetails(doc.id);
  }

  uploadVersion(): void {
    if (!this.selected || !this.versionFile || this.uploadingVersion) return;
    this.uploadingVersion = true; this.error = ''; this.success = '';
    this.api.addVersion(this.selected.id, this.versionFile).subscribe({
      next: version => {
        this.uploadingVersion = false; this.versionFile = null;
        this.success = `Version ${version.numero} envoyée. L’indexation démarre en arrière-plan.`;
        this.loadDetails(this.selected!.id); this.loadDocuments();
      },
      error: err => { this.uploadingVersion = false; this.error = this.messageFor(err, 'La nouvelle version n’a pas pu être ajoutée.'); }
    });
  }

  publish(version: DocumentVersion): void {
    if (!this.selected || this.publishingVersion !== null) return;
    this.publishingVersion = version.numero; this.error = ''; this.success = '';
    this.api.publish(this.selected.id, version.numero).subscribe({
      next: doc => { this.selected = doc; this.publishingVersion = null; this.success = `La version ${version.numero} est publiée.`; this.loadDocuments(); this.loadDetails(doc.id); },
      error: err => { this.publishingVersion = null; this.error = this.messageFor(err, 'Publication impossible. Vérifiez que l’indexation est terminée.'); }
    });
  }

  retire(doc: KnowledgeDocument): void {
    if (!window.confirm(`Retirer « ${doc.titre} » du corpus de recherche ?`)) return;
    this.retiring = true; this.error = ''; this.success = '';
    this.api.retire(doc.id).subscribe({
      next: retired => { this.retiring = false; this.selected = retired; this.success = 'Document retiré. La suppression de ses passages est en cours.'; this.loadDocuments(); this.loadDetails(retired.id); },
      error: err => { this.retiring = false; this.error = this.messageFor(err, 'Le document n’a pas pu être retiré.'); }
    });
  }

  retry(job: DocumentSyncJob): void {
    if (job.statut !== 'FAILED' || this.retryingJob) return;
    this.retryingJob = job.id; this.error = ''; this.success = '';
    this.api.retry(job.id).subscribe({
      next: () => { this.retryingJob = null; this.success = 'Traitement relancé.'; this.refreshJobs(); if (this.selected) this.loadDetails(this.selected.id); },
      error: err => { this.retryingJob = null; this.error = this.messageFor(err, 'Impossible de relancer le traitement.'); }
    });
  }

  download(version: DocumentVersion): void {
    if (!this.selected) return;
    this.api.download(this.selected.id, version.numero).subscribe({
      next: blob => {
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a'); link.href = url; link.download = version.nom_original; link.click();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      },
      error: err => this.error = this.messageFor(err, 'Téléchargement impossible.')
    });
  }

  formatSize(bytes: number): string {
    if (bytes < 1024) return `${bytes} o`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} Ko`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} Mo`;
  }

  jobForVersion(versionId: string): DocumentSyncJob | undefined {
    return this.jobs.find(job => job.document_version_id === versionId && ['PENDING', 'RUNNING', 'FAILED'].includes(job.statut));
  }

  trackDocument(_: number, item: KnowledgeDocument): string { return item.id; }
  trackVersion(_: number, item: DocumentVersion): string { return item.id; }
  trackJob(_: number, item: DocumentSyncJob): string { return item.id; }
  auditLabel(action: string): string {
    const labels: Record<string, string> = {
      CREATED: 'Document ajouté', METADATA_UPDATED: 'Informations modifiées',
      VERSION_UPLOADED: 'Nouvelle version envoyée', PUBLISHED: 'Version publiée',
      RETIRED: 'Document retiré', RETRY_REQUESTED: 'Traitement relancé'
    };
    return labels[action] || action;
  }

  private loadDocuments(showSpinner = true): void {
    if (showSpinner) this.loading = true;
    this.api.list().subscribe({
      next: docs => { this.documents = docs; this.loading = false; if (this.selected) { const refreshed = docs.find(doc => doc.id === this.selected?.id); if (refreshed) this.selected = refreshed; } },
      error: err => { this.loading = false; this.error = this.messageFor(err, 'Impossible de charger les documents.'); }
    });
  }

  private loadDetails(id: string): void {
    this.api.versions(id).subscribe({ next: items => this.versions = items, error: err => this.error = this.messageFor(err, 'Impossible de charger les versions.') });
    this.api.audit(id).subscribe({ next: items => this.auditEvents = items, error: err => this.error = this.messageFor(err, 'Impossible de charger l’historique.') });
    this.api.jobs(id).subscribe({ next: items => this.jobs = items, error: err => this.error = this.messageFor(err, 'Impossible de charger le suivi.') });
  }

  private refreshJobs(): void { this.api.jobs(this.selected?.id).subscribe({ next: items => this.jobs = items }); }
  private messageFor(error: HttpErrorResponse, fallback: string): string {
    const detail = error.error?.detail;
    if (typeof detail === 'string') return detail;
    if (error.status === 0) return 'Serveur injoignable. Vérifiez que l’API est démarrée.';
    if (error.status === 401) return 'Votre session a expiré. Reconnectez-vous.';
    if (error.status === 403) return 'Cette action est réservée aux responsables et administrateurs.';
    return fallback;
  }
  private emptyForm(): { titre: string; categorie: string; institution: 'IIT' | 'ISB'; parcours_id: string } { return { titre: '', categorie: '', institution: 'IIT', parcours_id: '' }; }
}
