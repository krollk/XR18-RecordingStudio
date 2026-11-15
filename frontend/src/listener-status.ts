import type {Song} from './song-types';
import type {ReferenceInfo} from './useReferencePlayback';

export function listenerStatus(song:Song,reference:ReferenceInfo|null):'checked'|'review'|null {
  const verification=reference?.verification,sections=song.arrangement?.sections||[];
  if(!verification)return null;
  if(verification.needs_review)return 'review';
  if(verification.available&&sections.length>0&&sections.every(s=>verification.sections.includes(s.id)))return 'checked';
  return verification.sections.length>0?'review':null;
}
