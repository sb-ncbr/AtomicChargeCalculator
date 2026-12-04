import { baseApiUrl } from "@acc/api/base";
import { deleteCalculation } from "@acc/api/calculations/calculations";
import { compute, getMolecules, setup } from "@acc/api/compute/compute";
import { AdvancedSettings, ComputationConfig } from "@acc/api/compute/types";
import { downloadCalculation } from "@acc/api/files/files";
import MolstarPartialCharges from "@acc/lib/viewer/viewer";
import { useMutation, useQueryClient } from "@tanstack/react-query";

type SetupMutationData = {
  fileHashes: string[];
  settings?: AdvancedSettings;
};

type ComputationMutationData = {
  computationId?: string;
  fileHashes: string[];
  configs: ComputationConfig[];
  settings?: AdvancedSettings;
};

type LoadMmcifMutationData = {
  molstar: MolstarPartialCharges;
  computationId: string;
  molecule?: string;
};

export const useComputationMutations = () => {
  const queryClient = useQueryClient();

  const deleteMutation = useMutation({
    mutationFn: deleteCalculation,
  });

  const downloadMutation = useMutation({
    mutationFn: downloadCalculation,
  });

  const getMoleculesMutation = useMutation({
    mutationFn: getMolecules,
  });

  const setupMutation = useMutation({
    mutationFn: async ({ fileHashes, settings }: SetupMutationData) =>
      await setup(fileHashes, settings),
  });

  const computeMutation = useMutation({
    mutationFn: async ({
      computationId,
      fileHashes,
      settings,
      configs,
    }: ComputationMutationData) =>
      await compute(fileHashes, configs, computationId ?? undefined, settings),
    // A calculation changes the methods its computation is listed with.
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: ["calculations", "list"] }),
  });

  const loadMmcifMutation = useMutation({
    mutationFn: async ({
      molstar,
      computationId,
      molecule = "",
    }: LoadMmcifMutationData) => {
      const search = molecule
        ? `?molecule=${encodeURIComponent(molecule)}`
        : "";
      await molstar.load(
        `${baseApiUrl}/charges/${computationId}/mmcif${search}`,
        "mmcif",
        "ACC"
      );
    },
  });

  return {
    deleteMutation,
    downloadMutation,
    getMoleculesMutation,
    setupMutation,
    computeMutation,
    loadMmcifMutation,
  };
};
