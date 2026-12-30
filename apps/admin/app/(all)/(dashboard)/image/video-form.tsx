/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Controller, useForm } from "react-hook-form";
import { Button } from "@makeplane/propel/components/button";
import { InputField } from "@makeplane/propel/components/input-field";
import { setToast } from "@plane/blocks/toast";
import type { IFormattedInstanceConfiguration, TInstanceVideoConfigurationKeys } from "@plane/types";
// hooks
import { useInstance } from "@/hooks/store";

type Props = {
  config: IFormattedInstanceConfiguration;
};

type TFormValues = Record<TInstanceVideoConfigurationKeys, string>;

// The server has the same limit
const MAX_SIZE = 500;

export function InstanceVideoConfigForm(props: Props) {
  const { config } = props;
  // store hooks
  const { updateInstanceConfigurations } = useInstance();
  // form data
  const {
    handleSubmit,
    control,
    reset,
    formState: { isDirty, isSubmitting },
  } = useForm<TFormValues>({ defaultValues: { VIDEO_SIZE_LIMIT_MB: config.VIDEO_SIZE_LIMIT_MB ?? "100" } });

  const onSubmit = async (formData: TFormValues) => {
    try {
      await updateInstanceConfigurations(formData);
      reset(formData);
      setToast({ type: "success", title: "Success", message: "The video limit was saved." });
    } catch (error) {
      console.error(error);
      setToast({ type: "error", title: "Error", message: "The video limit could not be saved. Try again." });
    }
  };

  return (
    <div className="space-y-8">
      <div className="grid w-full grid-cols-1 gap-x-16 gap-y-8 lg:grid-cols-2">
        <Controller
          control={control}
          name="VIDEO_SIZE_LIMIT_MB"
          rules={{
            validate: (value) => {
              const size = Number(value);
              return (
                (Number.isInteger(size) && size >= 1 && size <= MAX_SIZE) ||
                `Enter a whole number from 1 to ${MAX_SIZE}.`
              );
            },
          }}
          render={({ field: { value, onChange, ref }, fieldState }) => (
            <InputField
              size="lg"
              orientation="vertical"
              id="VIDEO_SIZE_LIMIT_MB"
              name="VIDEO_SIZE_LIMIT_MB"
              type="number"
              min={1}
              max={MAX_SIZE}
              label="Largest video (MB)"
              value={value}
              onChange={onChange}
              ref={ref}
              error={fieldState.error?.message}
              hint="For videos that people add to descriptions, comments and pages. They use space on your server."
            />
          )}
        />
      </div>
      <Button
        variant="primary"
        size="md"
        stretch="auto"
        onClick={handleSubmit(onSubmit)}
        loading={isSubmitting}
        disabled={!isDirty}
        label={isSubmitting ? "Saving" : "Save changes"}
      />
    </div>
  );
}
