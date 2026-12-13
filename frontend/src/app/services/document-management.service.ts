import { Injectable, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';

export interface KnowledgeDocument {
  id: string;
  titre: string;
  categorie: string;
  institution: 'IIT' | 'ISB';
  parcours_id: string | null;
  nom: string;
  type: string;
  taille_octets: number | null;
  statut_publication: 'BROUILLON' | 'PUBLIE' | 'RETIRE';
  version_courante: number;
  date_ajout: string;
  date_modification: string | null;
  date_publication: string | null;
  etat_extraction: string | null;
  message_extraction: string | null;
}

export interface DocumentVersion {
  id: string;
  numero: number;
  nom_original: string;
  type_mime: string;
  taille_octets: number;
  hash_sha256: string;
  statut: string;
  etat_extraction: string;
  message_extraction: string | null;
  cree_par_id: string | null;
  date_creation: string;
}

export interface DocumentSyncJob {
  id: string;
  document_id: string | null;
  document_version_id: string | null;
  operation: string;
  statut: 'PENDING' | 'RUNNING' | 'SUCCESS' | 'FAILED' | 'CANCELLED';
  tentatives: number;
  max_tentatives: number;
  derniere_erreur: string | null;
  date_creation: string;
  date_debut: string | null;
  date_fin: string | null;
}

export interface DocumentAuditEvent {
  id: string;
  action: string;
  details: Record<string, unknown>;
  date_creation: string;
  acteur_id: string | null;
  document_version_id: string | null;
}

export interface Formation { id: string; nom: string; etablissement: 'IIT' | 'ISB'; }

@Injectable({ providedIn: 'root' })
export class DocumentManagementService {
  private http = inject(HttpClient);
  private base = '/api/documents';

  list(): Observable<KnowledgeDocument[]> { return this.http.get<KnowledgeDocument[]>(`${this.base}/knowledge`); }
  get(id: string): Observable<KnowledgeDocument> { return this.http.get<KnowledgeDocument>(`${this.base}/knowledge/${id}`); }
  create(data: { titre: string; categorie: string; institution: string; parcours_id: string | null; file: File }): Observable<KnowledgeDocument> {
    const body = new FormData();
    body.set('titre', data.titre);
    body.set('categorie', data.categorie);
    body.set('institution', data.institution);
    if (data.parcours_id) body.set('parcours_id', data.parcours_id);
    body.set('file', data.file);
    return this.http.post<KnowledgeDocument>(`${this.base}/knowledge`, body);
  }
  update(id: string, data: Partial<Pick<KnowledgeDocument, 'titre' | 'categorie' | 'institution' | 'parcours_id'>>): Observable<KnowledgeDocument> {
    return this.http.patch<KnowledgeDocument>(`${this.base}/knowledge/${id}`, data);
  }
  versions(id: string): Observable<DocumentVersion[]> { return this.http.get<DocumentVersion[]>(`${this.base}/knowledge/${id}/versions`); }
  addVersion(id: string, file: File): Observable<DocumentVersion> {
    const body = new FormData(); body.set('file', file);
    return this.http.post<DocumentVersion>(`${this.base}/knowledge/${id}/versions`, body);
  }
  publish(id: string, version_number: number): Observable<KnowledgeDocument> {
    return this.http.post<KnowledgeDocument>(`${this.base}/knowledge/${id}/publish`, { version_number });
  }
  retire(id: string): Observable<KnowledgeDocument> { return this.http.delete<KnowledgeDocument>(`${this.base}/knowledge/${id}`); }
  audit(id: string): Observable<DocumentAuditEvent[]> { return this.http.get<DocumentAuditEvent[]>(`${this.base}/knowledge/${id}/audit`); }
  jobs(id?: string): Observable<DocumentSyncJob[]> {
    return this.http.get<DocumentSyncJob[]>(`${this.base}/sync-jobs`, { params: id ? { document_id: id } : {} });
  }
  retry(jobId: string): Observable<DocumentSyncJob> { return this.http.post<DocumentSyncJob>(`${this.base}/sync-jobs/${jobId}/retry`, {}); }
  download(id: string, version: number): Observable<Blob> {
    return this.http.get(this.downloadUrl(id, version), { responseType: 'blob' });
  }
  formations(): Observable<{ items: Formation[] }> { return this.http.get<{ items: Formation[] }>('/api/parcours'); }
  downloadUrl(id: string, version: number): string { return `${this.base}/knowledge/${id}/versions/${version}/download`; }
}
