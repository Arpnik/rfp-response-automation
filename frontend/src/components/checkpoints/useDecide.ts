import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../../api/client';
import type { Checkpoint } from '../../api/types';
import { useReviewer } from '../../lib/reviewer';

/** Records a decision on a checkpoint; the backend stores it first, then resumes the paused run (D3). */
export function useDecide(cp: Checkpoint) {
  const { reviewer } = useReviewer();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { status: string; decision: unknown; notes?: string }) =>
      api.decide(cp.rfp_ref, cp.id, { ...v, reviewer }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['rfp', cp.rfp_ref] });
      qc.invalidateQueries({ queryKey: ['rfps'] });
    },
  });
}
